from datetime import datetime, timezone
import json
import re
import wave

import av
from PIL import Image
import pytest
import requests

from restfinder.social_video import (
    _instagram_reference_pattern,
    DatabaseRestaurant,
    NominatimGeocoder,
    build_manifest,
    choose_existing_match,
    extract_audio,
    extract_frames,
    fallback_id,
    inspect_draft,
    inspect_source_status,
    in_nyc_metro,
    local_media_caption,
    local_media_paths,
    normalize_extraction,
    social_identity,
    validate_draft,
    validate_manifest,
    validate_social_download_url,
)


def test_local_media_directory_uses_natural_slide_order(tmp_path):
    (tmp_path / "slide-10.png").write_bytes(b"image")
    (tmp_path / "slide-2.jpg").write_bytes(b"image")
    (tmp_path / "slide-1.webp").write_bytes(b"image")
    (tmp_path / "notes.txt").write_text("ignore me")
    (tmp_path / ".hidden.png").write_bytes(b"image")

    assert [path.name for path in local_media_paths(tmp_path)] == [
        "slide-1.webp",
        "slide-2.jpg",
        "slide-10.png",
    ]


def test_local_media_directory_rejects_an_empty_selection(tmp_path):
    (tmp_path / "notes.txt").write_text("no media")

    with pytest.raises(ValueError, match="No supported image or video"):
        local_media_paths(tmp_path)


def test_local_media_directory_reads_an_exact_caption_file(tmp_path):
    (tmp_path / "caption.txt").write_text("  Top 10 omakase spots\n\nSave this list  ")

    assert local_media_caption(tmp_path) == "Top 10 omakase spots Save this list"


def test_social_identity_canonicalizes_supported_urls():
    instagram = social_identity(
        "https://instagram.com/p/DcU1FfROXHZ/?utm_source=ig_web_copy_link"
    )
    assert instagram.platform == "instagram"
    assert instagram.post_id == "DcU1FfROXHZ"
    assert instagram.canonical_url == "https://www.instagram.com/p/DcU1FfROXHZ/"

    creator_prefixed_instagram = social_identity(
        "https://www.instagram.com/angelhuangny/reel/DcU1FfROXHZ/"
    )
    assert creator_prefixed_instagram.platform == "instagram"
    assert creator_prefixed_instagram.post_id == "DcU1FfROXHZ"
    assert (
        creator_prefixed_instagram.canonical_url
        == "https://www.instagram.com/reel/DcU1FfROXHZ/"
    )

    tiktok = social_identity("https://m.tiktok.com/@food/video/123456?is_from_webapp=1")
    assert tiktok.platform == "tiktok"
    assert tiktok.post_id == "123456"
    assert tiktok.canonical_url == "https://www.tiktok.com/@food/video/123456"

    tiktok_photo = social_identity("https://www.tiktok.com/@food/photo/987654?lang=en")
    assert tiktok_photo.platform == "tiktok"
    assert tiktok_photo.post_id == "987654"
    assert tiktok_photo.canonical_url == "https://www.tiktok.com/@food/photo/987654"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/video/1",
        "https://www.instagram.com/accounts/login/",
        "https://www.instagram.com/creator/reel/DcU1FfROXHZ/extra/",
        "https://www.tiktok.com/@food",
    ],
)
def test_social_identity_rejects_unsupported_urls(url):
    with pytest.raises(ValueError):
        social_identity(url)


def test_instagram_reference_pattern_matches_only_equivalent_post_urls():
    pattern = _instagram_reference_pattern("DcU1FfROXHZ")
    equivalent_urls = [
        "https://www.instagram.com/p/DcU1FfROXHZ/",
        "https://instagram.com/reel/DcU1FfROXHZ/",
        "https://www.instagram.com/tv/DcU1FfROXHZ",
        "https://www.instagram.com/angelhuangny/reel/DcU1FfROXHZ/",
    ]
    unrelated_urls = [
        "https://example.com/p/DcU1FfROXHZ/",
        "http://www.instagram.com/p/DcU1FfROXHZ/",
        "https://www.instagram.com/p/different/",
        "https://www.instagram.com/creator/reel/DcU1FfROXHZ/extra/",
    ]

    assert all(re.fullmatch(pattern, url) for url in equivalent_urls)
    assert not any(re.fullmatch(pattern, url) for url in unrelated_urls)


def test_social_download_url_requires_https_platform_host():
    validate_social_download_url("https://vm.tiktok.com/abc123/")

    with pytest.raises(ValueError):
        validate_social_download_url("http://www.instagram.com/p/DcU1FfROXHZ/")


def test_inspect_source_status_reports_new_and_existing_sources():
    new_source = {
        "reference": "https://www.instagram.com/p/new/",
        "imported": False,
        "restaurants": [],
    }
    existing_source = {
        "reference": "https://www.instagram.com/p/existing/",
        "imported": True,
        "restaurants": [
            {
                "restaurant_id": "nyc_dohmh:1",
                "name": "Cafe China",
                "type": "Restaurant",
                "source": "nyc_dohmh",
                "added_at": "2026-08-24T00:00:00Z",
            }
        ],
    }

    assert "Imported: no" in inspect_source_status(new_source)
    rendered = inspect_source_status(existing_source)
    assert "Imported: yes" in rendered
    assert "nyc_dohmh:1" in rendered


def test_normalize_extraction_deduplicates_and_requires_evidence():
    payload = {
        "venues": [
            {
                "rank": 1,
                "name": "CAFE CHINA",
                "type": "Restaurant",
                "neighborhood": "Midtown",
                "address": None,
                "confidence": 0.8,
                "evidence": [
                    {"kind": "speech", "text": "Cafe China", "timestamp_seconds": 2.0}
                ],
            },
            {
                "rank": None,
                "name": "Cafe China",
                "type": "Restaurant",
                "neighborhood": None,
                "address": None,
                "confidence": 0.95,
                "evidence": [
                    {
                        "kind": "overlay",
                        "text": "59 W 37th St",
                        "timestamp_seconds": 3.0,
                    }
                ],
            },
            {
                "rank": 2,
                "name": "Ungrounded",
                "type": "Bars",
                "neighborhood": None,
                "address": None,
                "confidence": 0.4,
                "evidence": [],
            },
        ]
    }

    venues = normalize_extraction(payload)

    assert len(venues) == 1
    assert venues[0]["name"] == "Cafe China"
    assert venues[0]["confidence"] == 0.95
    assert len(venues[0]["evidence"]) == 2
    assert venues[0]["candidate_id"].startswith("candidate:")


def restaurant(
    identifier: str,
    *,
    name: str = "Cafe China",
    source: str = "nyc_dohmh",
    current: bool = True,
    latitude: float = 40.7501,
) -> DatabaseRestaurant:
    return DatabaseRestaurant(
        id=identifier,
        source=source,
        name=name,
        type="Restaurant",
        address="59 W 37TH ST, Manhattan, 10018",
        latitude=latitude,
        longitude=-73.9821,
        current_dohmh=current,
    )


def test_choose_existing_match_prefers_current_exact_name():
    candidate = {"candidate_id": "candidate:1", "name": "CAFÉ CHINA"}
    rows = [
        restaurant("nyc_dohmh:old", current=False),
        restaurant("nyc_dohmh:new", current=True),
        restaurant("legacy:1", source="legacy_site", current=False),
    ]

    match = choose_existing_match(candidate, rows)

    assert match["restaurant_id"] == "nyc_dohmh:new"
    assert match["method"] == "unique_exact_current_dohmh"


def test_choose_existing_match_leaves_duplicate_permits_ambiguous_without_coordinates():
    candidate = {"candidate_id": "candidate:1", "name": "Cafe China"}
    rows = [restaurant("nyc_dohmh:1"), restaurant("nyc_dohmh:2", latitude=40.7502)]

    match = choose_existing_match(candidate, rows)

    assert match["status"] == "ambiguous"
    assert len(match["alternatives"]) == 2


def test_matching_keeps_canonical_identity_without_coordinates():
    from dataclasses import replace

    canonical = replace(restaurant("nyc_dohmh:1"), latitude=None, longitude=None)
    external = restaurant("social_video:1", source="social_video", current=False)
    candidate = {"candidate_id": "candidate:1", "name": "Cafe China"}
    match = choose_existing_match(candidate, [canonical, external])
    assert match["restaurant_id"] == canonical.id

    # A fuzzy coordinate search must not pass missing coordinates to distance math.
    candidate["name"] = "Cafe China Restaurant"
    assert choose_existing_match(candidate, [canonical], coordinates=(40.75, -73.98)) is None


def test_missing_coordinates_do_not_hide_duplicate_canonical_permits():
    from dataclasses import replace

    rows = [replace(restaurant(f"nyc_dohmh:{i}"), latitude=None) for i in range(2)]
    match = choose_existing_match(
        {"candidate_id": "candidate:1", "name": "Cafe China"},
        rows,
        coordinates=(40.75, -73.98),
    )
    assert match["status"] == "ambiguous"
    assert len(match["alternatives"]) == 2


class GeocodeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return [
            {
                "lat": "40.7501",
                "lon": "-73.9821",
                "display_name": "Cafe China, 59 West 37th Street, New York, NY",
            }
        ]


class GeocodeSession:
    def __init__(self):
        self.headers = {}
        self.calls = 0

    def get(self, *_args, **_kwargs):
        self.calls += 1
        return GeocodeResponse()


def test_geocoder_caches_nyc_results(tmp_path):
    session = GeocodeSession()
    cache = tmp_path / "geocode.json"
    geocoder = NominatimGeocoder(
        cache_path=cache,
        session=session,
        minimum_interval_seconds=0,
    )

    first = geocoder.geocode("Cafe China", "59 W 37th St")
    second = geocoder.geocode("Cafe China", "59 W 37th St")

    assert first == second
    assert first["latitude"] == 40.7501
    assert session.calls == 1
    assert json.loads(cache.read_text())


def test_nyc_metro_bounds_include_jersey_city():
    assert in_nyc_metro(40.7221015, -74.0402704)
    assert not in_nyc_metro(39.9526, -75.1652)


class MetroGeocodeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return [
            {
                "lat": "40.7221015",
                "lon": "-74.0402704",
                "display_name": "175 2nd Street, Jersey City, NJ 07302",
            }
        ]


class MetroGeocodeSession:
    def __init__(self):
        self.headers = {}
        self.params = None

    def get(self, _url, **kwargs):
        self.params = kwargs["params"]
        return MetroGeocodeResponse()


def test_geocoder_accepts_nyc_metro_address_without_forcing_nyc_suffix(tmp_path):
    session = MetroGeocodeSession()
    geocoder = NominatimGeocoder(
        cache_path=tmp_path / "geocode.json",
        session=session,
        minimum_interval_seconds=0,
    )

    result = geocoder.geocode(
        "Mango Mango Dessert", "175 2nd St, Jersey City, NJ 07302"
    )

    assert result["longitude"] == -74.0402704
    assert session.params["q"] == (
        "Mango Mango Dessert, 175 2nd St, Jersey City, NJ 07302"
    )
    assert session.params["viewbox"] == "-74.50,41.20,-73.20,40.40"


class FailedGeocodeResponse:
    def raise_for_status(self):
        raise requests.HTTPError("provider unavailable")


class NycGeocodeResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "features": [
                {
                    "geometry": {"coordinates": [-74.0059, 40.7396]},
                    "properties": {
                        "label": "55 GANSEVOORT STREET, New York, NY, USA",
                    },
                }
            ]
        }


class FallbackGeocodeSession:
    def __init__(self):
        self.headers = {}
        self.urls = []

    def get(self, url, **_kwargs):
        self.urls.append(url)
        if "nominatim" in url:
            return FailedGeocodeResponse()
        return NycGeocodeResponse()


def test_geocoder_falls_back_to_nyc_geosearch_on_provider_error(tmp_path):
    session = FallbackGeocodeSession()
    geocoder = NominatimGeocoder(
        cache_path=tmp_path / "geocode.json",
        session=session,
        minimum_interval_seconds=0,
    )

    result = geocoder.geocode("RH Guesthouse", "55 Gansevoort Street")

    assert result["provider"] == "NYC Planning GeoSearch"
    assert result["latitude"] == 40.7396
    assert session.urls == [
        "https://nominatim.openstreetmap.org/search",
        "https://geosearch.planninglabs.nyc/v2/search",
    ]


def test_extract_frames_supports_still_images(tmp_path):
    source = tmp_path / "overlay.png"
    Image.new("RGB", (1600, 900), "white").save(source)

    frames = extract_frames(source, tmp_path)

    assert frames[0][0] == 0
    with Image.open(frames[0][1]) as image:
        assert max(image.size) == 1280


def test_extract_audio_transcodes_audio_media(tmp_path):
    source = tmp_path / "source.wav"
    with wave.open(str(source), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16_000)
        output.writeframes(b"\0\0" * 1_600)

    result = extract_audio(source, tmp_path / "copy.wav")

    assert result is not None
    with wave.open(str(result), "rb") as output:
        assert output.getnchannels() == 1
        assert output.getframerate() == 16_000


def test_extract_audio_returns_none_for_invalid_media(tmp_path):
    source = tmp_path / "broken.mp4"
    source.write_bytes(b"not video")

    assert extract_audio(source, tmp_path / "audio.wav") is None


def test_extract_frames_keeps_scene_changes_between_regular_samples(tmp_path):
    source = tmp_path / "scenes.mp4"
    container = av.open(str(source), "w")
    stream = container.add_stream("mpeg4", rate=4)
    stream.width = 160
    stream.height = 90
    stream.pix_fmt = "yuv420p"
    for index in range(8):
        color = "white" if index < 4 else "black"
        frame = av.VideoFrame.from_image(Image.new("RGB", (160, 90), color))
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode(None):
        container.mux(packet)
    container.close()

    frames = extract_frames(source, tmp_path, interval_seconds=10, max_frames=10)

    assert len(frames) == 2
    assert frames[0][0] == 0
    assert frames[1][0] == 1


def approved_draft() -> dict:
    return {
        "schema_version": 1,
        "reference": "https://www.instagram.com/p/DcU1FfROXHZ/",
        "platform": "instagram",
        "post_id": "DcU1FfROXHZ",
        "theme": "Two places",
        "venues": [
            {
                "candidate_id": "candidate:1",
                "rank": 1,
                "name": "Cafe China",
                "type": "Restaurant",
                "evidence": [
                    {"kind": "speech", "text": "Cafe China", "timestamp_seconds": 2.0}
                ],
                "selected": True,
                "resolution": {
                    "status": "matched",
                    "restaurant_id": "nyc_dohmh:1",
                    "name": "Cafe China",
                },
            },
            {
                "candidate_id": "candidate:2",
                "rank": 2,
                "name": "Secret Bar",
                "type": "Hidden / Speakeasy",
                "evidence": [
                    {"kind": "overlay", "text": "1 Secret St", "timestamp_seconds": 6.0}
                ],
                "selected": True,
                "resolution": {
                    "status": "fallback",
                    "fallback_id": fallback_id("Secret Bar", 40.72, -73.99),
                    "name": "Secret Bar",
                    "address": "1 Secret St, New York, NY",
                    "latitude": 40.72,
                    "longitude": -73.99,
                },
            },
        ],
    }


def test_build_and_validate_manifest_from_reviewed_draft():
    draft = approved_draft()
    added_at = datetime(2026, 8, 24, tzinfo=timezone.utc)

    manifest = build_manifest(draft, added_at=added_at)

    validate_manifest(manifest)
    assert manifest["reference"] == draft["reference"]
    assert manifest["restaurants"][0] == {
        "restaurant_id": "nyc_dohmh:1",
        "type": "Restaurant",
    }
    assert manifest["restaurants"][1]["fallback"]["name"] == "Secret Bar"


def test_validate_draft_refuses_selected_unresolved_venue():
    draft = approved_draft()
    draft["venues"][0]["resolution"] = {"status": "unresolved"}

    with pytest.raises(ValueError, match="unresolved"):
        validate_draft(draft)


def test_validate_draft_refuses_unstable_fallback_id():
    draft = approved_draft()
    draft["venues"][1]["resolution"]["fallback_id"] = "social_video:wrong"

    with pytest.raises(ValueError, match="stable identity"):
        validate_draft(draft)


def test_validate_draft_accepts_reviewed_nyc_metro_fallback():
    draft = approved_draft()
    resolution = draft["venues"][1]["resolution"]
    resolution.update(
        {
            "fallback_id": fallback_id(
                "Mango Mango Dessert", 40.7221015, -74.0402704
            ),
            "name": "Mango Mango Dessert",
            "address": "175 2nd St, Jersey City, NJ 07302",
            "latitude": 40.7221015,
            "longitude": -74.0402704,
        }
    )

    validate_draft(draft)


def test_inspect_draft_displays_matches_and_fallbacks():
    review = inspect_draft(approved_draft())

    assert "nyc_dohmh:1" in review
    assert "social_video:" in review
    assert "Hidden / Speakeasy" in review


def test_analyze_reuses_zero_result_without_media_or_model(monkeypatch, tmp_path):
    import restfinder.social_video as social
    draft = {"schema_version": 1, "reference": "https://www.instagram.com/p/Zero/", "venues": []}
    monkeypatch.setattr(social, "source_import_status", lambda *a, **k: {"parsed": True, "draft": draft})
    monkeypatch.setattr(social, "download_social_media", lambda *a, **k: pytest.fail("cached source downloaded"))
    output = social.analyze(draft["reference"], source_url=None, output=tmp_path / "draft.json", connection_url="unused", client=None, geocoder=None, video_model="unused", transcription_model="unused")
    assert social.read_json_object(output) == draft


@pytest.mark.parametrize("local_url,requested_url", [
    ("https://www.instagram.com/p/Reviewed/", "https://www.instagram.com/p/Reviewed/"),
    ("https://www.tiktok.com/@original/video/123456", "https://www.tiktok.com/@renamed/video/123456"),
])
def test_analyze_keeps_locally_reviewed_draft(monkeypatch, tmp_path, local_url, requested_url):
    import restfinder.social_video as social
    cached = {"reference": requested_url, "venues": []}
    reviewed = {**cached, "reference": local_url, "review_note": "human correction"}
    output = tmp_path / "draft.json"
    social.write_json_atomic(reviewed, output)
    monkeypatch.setattr(social, "source_import_status", lambda *a, **k: {"parsed": True, "draft": cached})
    social.analyze(cached["reference"], source_url=None, output=output, connection_url="unused", client=None, geocoder=None, video_model="unused", transcription_model="unused")
    assert social.read_json_object(output) == reviewed


@pytest.mark.parametrize("url,complete,expected", [
    ("https://www.instagram.com/reel/Video/", False, True),
    ("https://www.tiktok.com/@test/photo/1234", False, False),
    ("https://www.tiktok.com/@test/photo/1234", True, True),
])
def test_empty_extraction_is_saved_only_after_complete_media(monkeypatch, tmp_path, url, complete, expected):
    import restfinder.social_video as social
    monkeypatch.setattr(social, "source_import_status", lambda *a, **k: {"parsed": False})
    media = social.MediaDownload(social.social_identity(url), None, "caption", [tmp_path / "media.jpg"])
    monkeypatch.setattr(social, "download_social_media", lambda *a: media)
    monkeypatch.setattr(social, "extract_audio", lambda *a: None)
    monkeypatch.setattr(social, "extract_frames", lambda *a, **k: [])
    monkeypatch.setattr(social, "extract_venues_with_openai", lambda *a, **k: {"theme": "other", "venues": []})
    recorded = []
    monkeypatch.setattr(social, "record_reviewed_source", lambda *a, **k: recorded.append(k["draft"]))
    output = social.analyze(url, source_url=None, output=tmp_path / "draft.json", connection_url="unused", client=None, geocoder=None, video_model="unused", transcription_model="unused", complete_media=complete)
    assert social.read_json_object(output)["venues"] == []
    assert bool(recorded) is expected


def test_failed_extraction_is_not_recorded(monkeypatch, tmp_path):
    import restfinder.social_video as social
    url = "https://www.instagram.com/reel/Failed/"
    monkeypatch.setattr(social, "source_import_status", lambda *a, **k: {"parsed": False})
    monkeypatch.setattr(social, "download_social_media", lambda *a: social.MediaDownload(social.social_identity(url), None, "caption", [tmp_path / "media.jpg"]))
    monkeypatch.setattr(social, "extract_audio", lambda *a: None)
    monkeypatch.setattr(social, "extract_frames", lambda *a, **k: [])
    def fail(*a, **k):
        raise TimeoutError("model timed out")
    monkeypatch.setattr(social, "extract_venues_with_openai", fail)
    monkeypatch.setattr(social, "record_reviewed_source", lambda *a, **k: pytest.fail("failed source recorded"))
    with pytest.raises(TimeoutError):
        social.analyze(url, source_url=None, output=tmp_path / "draft.json", connection_url="unused", client=None, geocoder=None, video_model="unused", transcription_model="unused")


def test_all_carousel_images_reach_extractor(monkeypatch, tmp_path):
    import restfinder.social_video as social
    url = "https://www.tiktok.com/@test/photo/1234567"
    paths = [tmp_path / f"slide-{i}.jpg" for i in range(social.MAX_FRAMES + 1)]
    monkeypatch.setattr(social, "source_import_status", lambda *a, **k: {"parsed": False})
    monkeypatch.setattr(social, "download_social_media", lambda *a: social.MediaDownload(social.social_identity(url), None, "caption", paths))
    monkeypatch.setattr(social, "extract_audio", lambda *a: None)
    monkeypatch.setattr(social, "extract_frames", lambda path, *a, **k: [(0.0, path)])
    def extract(*a, **kwargs):
        assert [path for _, path in kwargs["frames"]] == paths
        return {"venues": []}
    monkeypatch.setattr(social, "extract_venues_with_openai", extract)
    social.analyze(url, source_url=None, output=tmp_path / "draft.json", connection_url="unused", client=None, geocoder=None, video_model="unused", transcription_model="unused")


def test_bounded_frames_cover_end_of_long_video(tmp_path):
    source = tmp_path / "long.mp4"
    container = av.open(str(source), "w")
    stream = container.add_stream("mpeg4", rate=2)
    stream.width, stream.height, stream.pix_fmt = 160, 90, "yuv420p"
    for index in range(40):
        # The distinct late scene would be lost by stopping after five frames.
        color = "white" if index < 36 else "black"
        frame = av.VideoFrame.from_image(Image.new("RGB", (160, 90), color))
        for packet in stream.encode(frame):
            container.mux(packet)
    for packet in stream.encode(None):
        container.mux(packet)
    container.close()
    frames = extract_frames(source, tmp_path, interval_seconds=1, max_frames=5)
    assert len(frames) == 5
    assert frames[0][0] == 0
    assert frames[-1][0] >= 18
    assert any(8 <= timestamp <= 12 for timestamp, _ in frames)
    with Image.open(frames[-1][1]) as last:
        assert sum(last.getpixel((80, 45))) < 30
