from ticketwatch.config import Settings, Config
from ticketwatch.matching import matches
from ticketwatch.models import Show, Watch, ProviderResult
from ticketwatch.providers import bookmyshow as bms, district
from ticketwatch import runner
from ticketwatch.state import State


def show(**kw):
    base = dict(provider="district", theatre="PVR Palazzo, The Nexus Vijaya Mall, Chennai", date="2026-12-17",
                time="09:55 AM", url="http://x", language="Tamil", format="IMAX 3D", seats=40)
    base.update(kw)
    return Show(**base)


def test_matching_theatre_language_format_seats():
    w = Watch("w", "m", "chennai", theatres=["palazzo"], languages=["tamil"], formats=["imax"], min_seats=2)
    assert matches(show(), w)
    assert not matches(show(theatre="AGS Cinemas"), w)
    assert not matches(show(language="Hindi"), w)
    assert not matches(show(format="2D"), w)
    assert not matches(show(seats=1), w)
    assert not matches(show(bookable=False), w)
    assert matches(show(), Watch("w", "m", "c"))           # no filters = anything
    assert not matches(show(date="2026-12-18"), Watch("w", "m", "c", dates=["2026-12-17"]))


def test_theatre_match_is_punctuation_and_order_insensitive():
    w = Watch("w", "m", "c", theatres=["pvr: palazzo"])
    assert matches(show(), w)


def test_bookmyshow_parse_shows():
    state = {"q": {"card": {
        "additionalData": {"venueName": "Devi Cineplex: Anna Salai, Chennai"},
        "showtimesSections": [{"showtimes": [
            {"additionalData": {"showDateCode": "20261217", "showTime": "09:55 AM", "availStatus": "1", "attributes": "DEVI"}},
            {"additionalData": {"showDateCode": "20261217", "showTime": "01:20 PM", "availStatus": "0"}},
        ]}]}}}
    out = bms.parse_shows(state, label="avengers-doomsday", language="English", page_url="u")
    assert len(out) == 2
    assert out[0].theatre.startswith("Devi") and out[0].date == "2026-12-17"
    assert [s.bookable for s in out] == [True, False]


def test_bookmyshow_discovery_and_variants():
    html = '<a href="/movies/chennai/avengers-doomsday/ET00439706">x</a><a href="/movies/chennai/other/ET1">y</a>'
    assert bms.find_movie_events(html, "Avengers: Doomsday") == {"ET00439706": "avengers-doomsday"}
    st = {"a": [{"eventCode": "ET2", "eventUrl": "avengers-doomsday-tamil", "language": "Tamil"}]}
    assert bms.parse_variants(st) == {"ET2": ("avengers-doomsday-tamil", "Tamil")}
    assert bms.parse_date_codes({"x": {"dateCode": "20261218"}, "y": {"dateCode": "20261217"}}) == ["20261217", "20261218"]


def test_district_parse_and_discovery():
    data = {"nearbyCinemas": [{"cinemaInfo": {"name": "AGS Cinemas, T. Nagar, Chennai"}, "sessions": [
        {"showDate": "2026-12-17", "showTimeText": "06:00 AM", "lang": "Tamil", "scrnFmt": "IMAX", "avail": 12, "audi": "S1"},
        {"showDate": "2026-12-17", "showTimeText": "09:00 AM", "lang": "Tamil", "scrnFmt": "IMAX", "avail": 0, "audi": "S1"},
    ]}]}
    out = district.parse_shows(data, page_url="u")
    assert [(s.seats, s.bookable) for s in out] == [(12, True), (0, False)]
    html = '<a href="/movies/avengers-doomsday-movie-tickets-in-chennai-MV176735">'
    assert district.find_movie(html, "Avengers: Doomsday") == ("avengers-doomsday", "MV176735")
    assert district.find_movie(html, "Batman") is None


class FakeProvider:
    def __init__(self, shows):
        self.shows = shows

    def fetch(self, client, watch):
        return ProviderResult("district", list(self.shows))


class Sink:
    name = "sink"

    def __init__(self):
        self.msgs = []

    def send(self, m):
        self.msgs.append(m)


def test_runner_notifies_once_then_again_after_sellout(tmp_path, monkeypatch):
    prov = FakeProvider([show()])
    monkeypatch.setattr(runner, "get_provider", lambda name: prov)
    cfg = Config(Settings(), [], [Watch("w", "Avengers", "chennai", providers=["district"], theatres=["palazzo"])])
    sink, st = Sink(), State(str(tmp_path / "s.json"))
    c = object()
    assert runner.run_once(cfg, [sink], st, client=c) == 1
    assert runner.run_once(cfg, [sink], st, client=c) == 0          # same show: no repeat
    prov.shows = []                                                 # sold out / gone
    runner.run_once(cfg, [sink], st, client=c)
    prov.shows = [show()]                                           # comes back
    assert runner.run_once(cfg, [sink], st, client=c) == 1
    assert len(sink.msgs) == 2 and "Avengers" in sink.msgs[0].title


def test_outage_does_not_reset_state(tmp_path, monkeypatch):
    prov = FakeProvider([show()])
    monkeypatch.setattr(runner, "get_provider", lambda name: prov)
    cfg = Config(Settings(), [], [Watch("w", "Avengers", "chennai", providers=["district"])])
    sink, st = Sink(), State(str(tmp_path / "s.json"))
    runner.run_once(cfg, [sink], st, client=object())

    def boom(client, watch):
        raise RuntimeError("blocked")
    prov.fetch = boom
    runner.run_once(cfg, [sink], st, client=object())
    prov.fetch = lambda client, watch: ProviderResult("district", [show()])
    assert runner.run_once(cfg, [sink], st, client=object()) == 0   # no duplicate alert after outage


def test_repeated_failure_alerts_once(tmp_path, monkeypatch):
    class Bad:
        def fetch(self, c, w):
            raise RuntimeError("403")
    monkeypatch.setattr(runner, "get_provider", lambda name: Bad())
    cfg = Config(Settings(alert_after_failures=2), [], [Watch("w", "m", "c", providers=["district"])])
    sink, st = Sink(), State(str(tmp_path / "s.json"))
    for _ in range(4):
        runner.run_once(cfg, [sink], st, client=object())
    assert len(sink.msgs) == 1 and "keeps failing" in sink.msgs[0].title
