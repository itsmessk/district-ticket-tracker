import pytest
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
    prov = FakeProvider([])
    monkeypatch.setattr(runner, "get_provider", lambda name: prov)
    cfg = Config(Settings(), [], [Watch("w", "Avengers", "chennai", providers=["district"], theatres=["palazzo"])])
    sink, st = Sink(), State(str(tmp_path / "s.json"))
    c = object()
    assert runner.run_once(cfg, [sink], st, client=c) == 0          # first look: movie not open yet
    prov.shows = [show()]
    assert runner.run_once(cfg, [sink], st, client=c) == 1
    assert runner.run_once(cfg, [sink], st, client=c) == 0          # same show: no repeat
    prov.shows = []                                                 # sold out / gone
    runner.run_once(cfg, [sink], st, client=c)
    prov.shows = [show()]                                           # comes back
    assert runner.run_once(cfg, [sink], st, client=c) == 1
    assert len(sink.msgs) == 3 and "Avengers" in sink.msgs[1].title   # [0] is the 'now watching' note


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


def test_first_look_at_open_movie_is_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "get_provider", lambda name: FakeProvider([show(), show(time="01:00 PM")]))
    cfg = Config(Settings(), [], [Watch("w", "Avengers", "chennai", providers=["district"])])
    sink, st = Sink(), State(str(tmp_path / "s.json"))
    assert runner.run_once(cfg, [sink], st, client=object()) == 0
    assert "already on sale" in sink.msgs[0].lines[0]
    assert runner.run_once(cfg, [sink], st, client=object()) == 0


# --- Telegram command handling ---------------------------------------------------------
from ticketwatch.bot import Commands
from ticketwatch.runtime import RuntimeStore

THEATRES = ["AGS Cinemas, Villivakkam, Chennai", "Sample Murugan Cinemas, Chennai", "PVR Palazzo, Chennai"]


def make_cmds(tmp_path):
    store = RuntimeStore(str(tmp_path / "runtime.json"), [Watch("a", "Avengers: Doomsday", "chennai", providers=["district"])])
    woke = []
    return Commands(store, lambda: woke.append(1), lambda w: THEATRES, 300), store, woke


def test_bot_theatre_and_filters_persist(tmp_path):
    c, store, woke = make_cmds(tmp_path)
    r = c.handle("/theatre add 1 Sample")
    assert "Sample Murugan" in r and store.watches[0].theatres == ["Sample"] and woke
    assert "already" in c.handle("/theatre add 1 sample")
    c.handle("/set 1 languages Tamil, Telugu")
    c.handle("/set 1 seats 3")
    assert "Bad" in c.handle("/set 1 dates 19-12-2026")
    c.handle("/set 1 dates 2026-12-19")
    reloaded = RuntimeStore(str(tmp_path / "runtime.json"), [])        # survives restart
    w = reloaded.watches[0]
    assert (w.theatres, w.languages, w.min_seats, w.dates) == (["Sample"], ["Tamil", "Telugu"], 3, ["2026-12-19"])
    c.handle("/theatre remove 1 SAMPLE")
    assert store.watches[0].theatres == []


def test_bot_add_remove_pause_interval_and_errors(tmp_path):
    c, store, _ = make_cmds(tmp_path)
    c.handle("/add Dune Part Three @ chennai")
    assert [w.movie for w in store.watches] == ["Avengers: Doomsday", "Dune Part Three"]
    assert "No watch number 9" in c.handle("/remove 9")
    c.handle("/remove 2")
    assert len(store.watches) == 1
    c.handle("/pause")
    assert store.paused and "PAUSED" in c.handle("/list")
    assert "30 or more" in c.handle("/interval 5")
    c.handle("/interval 60")
    assert store.interval == 60
    assert "Unknown" in c.handle("/nope") and "/help" in c.handle("hello")
    assert "Sample" in c.handle("/theatres")


# --- seat release detection ---------------------------------------------------------------
from ticketwatch.seats import detect, snapshot


def tiered(platinum, gold, silver):
    return show(seats=None, areas=(("PLATINUM", platinum, 40), ("GOLD", gold, 60), ("SILVER", silver, 200)))


def test_held_back_top_tier_release_is_detected():
    ref = snapshot(tiered(0, 20, 50))
    rel, ref = detect(ref, tiered(0, 8, 10), 5)             # lots booked: nothing released
    assert not rel
    rel, ref = detect(ref, tiered(12, 8, 10), 5)            # platinum released after the rush
    assert [(t, a, b) for t, a, b in rel.tiers] == [("PLATINUM", 0, 12)]
    assert rel.total == (18, 30) and "PLATINUM 0 -> 12" in rel.text()
    assert rel.text(tiered(12, 8, 10)) == "PLATINUM 0 -> 12 | total 18 -> 30 seats | now: GOLD 8, SILVER 10"
    rel, ref = detect(ref, tiered(12, 8, 10), 5)            # same numbers next check: no repeat
    assert not rel


def test_small_cancellations_ignored_but_trickle_after_a_dip_counts():
    ref = snapshot(tiered(0, 20, 50))
    rel, ref = detect(ref, tiered(0, 21, 52), 5)            # +1/+2 cancellations: ignored
    assert not rel
    rel, ref = detect(ref, tiered(0, 5, 52), 5)             # gold sells down to 5 -> low-water mark drops
    rel, ref = detect(ref, tiered(0, 11, 52), 5)            # gold climbs +6 from the low point
    assert [t for t, *_ in rel.tiers] == ["GOLD"]


def test_seat_alert_off_and_no_tier_data():
    ref = snapshot(tiered(0, 20, 50))
    assert not detect(ref, tiered(30, 20, 50), 0)[0]
    plain = show(seats=10)
    rel, _ = detect(snapshot(plain), show(seats=25), 5)      # sites without tiers: total only
    assert rel.total == (10, 25) and not rel.tiers
    assert detect(None, tiered(1, 1, 1), 5)[0].total is None  # first sighting just records


def test_district_parses_tiers():
    data = {"c": {"cinemaInfo": {"name": "X"}, "sessions": [{"showDate": "2026-12-20", "showTimeText": "09:50 AM",
            "avail": 12, "areas": [{"label": "PLATINUM", "sAvail": 0, "sTotal": 40},
                                   {"label": "GOLD", "sAvail": 12, "sTotal": 60}, {"label": "GOLD", "sAvail": 1}]}]}}
    s = district.parse_shows(data, page_url="u")[0]
    assert s.areas == (("PLATINUM", 0, 40), ("GOLD", 12, 60), ("GOLD #2", 1, 0))


def test_runner_alerts_on_release_once(tmp_path, monkeypatch):
    prov = FakeProvider([tiered(0, 20, 50)])
    monkeypatch.setattr(runner, "get_provider", lambda name: prov)
    cfg = Config(Settings(), [], [Watch("w", "Avengers", "chennai", providers=["district"], seat_alert=5)])
    sink, st = Sink(), State(str(tmp_path / "s.json"))
    c = object()
    runner.run_once(cfg, [sink], st, client=c)                  # first look: silent
    prov.shows = [tiered(0, 8, 10)]
    assert runner.run_once(cfg, [sink], st, client=c) == 0
    prov.shows = [tiered(14, 8, 10)]
    assert runner.run_once(cfg, [sink], st, client=c) == 1
    assert "Seats released" in sink.msgs[-1].title and "PLATINUM 0->14" in " ".join(sink.msgs[-1].lines)
    assert runner.run_once(cfg, [sink], st, client=c) == 0      # not repeated
    st2 = State(str(tmp_path / "s.json")); st2.save()
    prov.shows = [tiered(14, 8, 10)]
    assert runner.run_once(cfg, [sink], State(str(tmp_path / "s.json")), client=c) == 0   # survives reload
    (State(str(tmp_path / "s.json"))).save()


def test_bot_seatalert_command(tmp_path):
    c, store, _ = make_cmds(tmp_path)
    c.handle("/set 1 seatalert 8")
    assert store.watches[0].seat_alert == 8 and "+8 seats" in c.handle("/list")
    c.handle("/set 1 seatalert off")
    assert store.watches[0].seat_alert == 0 and "off" in c.handle("/list")
    assert "number" in c.handle("/set 1 seatalert lots")


def test_new_show_alert_is_a_table_with_separate_language_and_format():
    w = Watch("w", "Avengers", "chennai")
    shows = [tiered(0, 8, 10), show(time="01:00 PM", seats=40, format="MS INFINITY VISION 3D", language="Hindi")]
    m = runner.format_messages(w, shows)[0]
    assert m.lines[1] == "Lang: Hindi | Infinity 3D"               # language and format in a heading
    assert "  Thu 17 Dec" in m.lines
    body = " | ".join(m.lines)
    assert "09:55 AM" in body and "Tamil" in body and "IMAX 3D" in body
    assert "Hindi" in body and "Infinity 3D" in body               # long format names are shortened
    assert "09:55 AM  40 seats" not in body and "01:00 PM  40 seats" in body
    assert max(len(x) for x in m.lines[1:]) <= 42                      # fits a phone screen
    assert "PLATINUM 0  GOLD 8  SILVER 10" in body                  # tier counts on the line below
    assert m.rich.startswith("<b>PVR Palazzo") and "<pre>" in m.rich and "</pre>" in m.rich
    assert "<b>Tickets open: Avengers</b>" in m.html() and "<pre>" in m.html()


def test_html_is_escaped_and_chunks_stay_small():
    w = Watch("w", "A<b>", "c")
    many = [show(theatre=f"T{i} & <Co>", time="09:55 AM") for i in range(60)]
    msgs = runner.format_messages(w, many)
    assert len(msgs) > 1 and all(len(m.html()) < 4096 for m in msgs)
    assert "<Co>" not in msgs[0].html() and "&lt;Co&gt;" in msgs[0].html()


def test_release_table():
    w = Watch("w", "Avengers", "chennai")
    rel, _ = detect(snapshot(tiered(0, 8, 10)), tiered(12, 8, 10), 5)
    m = runner.format_releases(w, [(tiered(12, 8, 10), rel)])[0]
    body = " | ".join(m.lines)
    assert "Seats released" in m.title and "released: PLATINUM 0->12 | total 18->30" in body
    assert "now: GOLD 8  SILVER 10" in body and "Lang: Tamil | IMAX 3D" in body


def test_short_format():
    from ticketwatch.formatting import short_format
    assert short_format("MS INFINITY VISION 3D") == "Infinity 3D" and short_format("2D") == "2D"


def test_district_discovers_all_language_groups():
    data = {"a": {"language": "English", "fmtGrpId": "Mm5d", "number_of_sessions": 0},
            "b": [{"language": "Tamil", "fmtGrpId": "chjP"}], "c": {"fmtGrpId": "", "language": "x"}}
    assert district.parse_groups(data) == {"Mm5d": "English", "chjP": "Tamil"}


def test_upgrade_records_new_languages_silently_once(tmp_path, monkeypatch):
    prov = FakeProvider([show(language="Tamil")])
    monkeypatch.setattr(runner, "get_provider", lambda name: prov)
    cfg = Config(Settings(), [], [Watch("w", "Avengers", "chennai", providers=["district"])])
    path = str(tmp_path / "s.json")
    sink, st = Sink(), State(path)
    runner.run_once(cfg, [sink], st, client=object())                  # old-style state: Tamil only
    st.data["schema"] = 1                                              # simulate a pre-upgrade state file
    st.save()
    prov.shows = [show(language="Tamil"), show(language="English"), show(language="English", time="01:00 PM")]
    sink.msgs.clear()
    st = State(path)
    assert runner.run_once(cfg, [sink], st, client=object()) == 0      # no flood of English alerts
    assert len(sink.msgs) == 1 and "English 2" in " ".join(sink.msgs[0].lines)
    prov.shows.append(show(language="Hindi"))                          # a genuinely new language later DOES alert
    assert runner.run_once(cfg, [sink], State(path), client=object()) == 1


def test_bot_shows_command(tmp_path):
    store = RuntimeStore(str(tmp_path / "r.json"), [Watch("a", "Avengers", "chennai", providers=["district"])])
    c = Commands(store, lambda: None, lambda w: [], 300, lambda w: ["table1", "table2"])
    assert c.handle("/shows") == "table1" + chr(10) * 2 + "table2"
    c2 = Commands(store, lambda: None, lambda w: [], 300, lambda w: [])
    assert "Nothing matching" in c2.handle("/shows 1")


def test_showtime_window():
    from ticketwatch.matching import in_window
    assert in_window("07:30 PM", "18:00-23:30") and not in_window("09:55 AM", "18:00-23:30")
    assert in_window("11:45 PM", "22:00-01:00") and in_window("12:30 AM", "22:00-01:00")
    assert not in_window("03:00 PM", "22:00-01:00")
    w = Watch("w", "m", "c", times="18:00-23:59")
    assert matches(show(time="08:00 PM"), w) and not matches(show(time="09:55 AM"), w)


def test_times_config_and_command(tmp_path):
    import pytest
    from ticketwatch.config import parse_watch
    assert parse_watch({"movie": "m", "city": "c", "times": "18:00-23:30"}).times == "18:00-23:30"
    with pytest.raises(ValueError):
        parse_watch({"movie": "m", "city": "c", "times": "evening"})
    store = RuntimeStore(str(tmp_path / "r.json"), [Watch("w", "m", "c")])
    c = Commands(store, lambda: None, lambda w: [], 180)
    assert "18:00-23:30" in c.handle("/set 1 times 18:00 - 23:30") and store.watches[0].times == "18:00-23:30"
    assert "must look like" in c.handle("/set 1 times soon")
    c.handle("/set 1 times clear")
    assert store.watches[0].times == ""


def test_email_notifier_sends_via_resend(monkeypatch):
    from ticketwatch.notifiers import build_notifier, Message
    import httpx
    monkeypatch.setenv("RESEND_API_KEY", "re_secret")
    monkeypatch.setenv("EMAIL_TO", "a@example.com, b@example.com")
    sent = {}

    def fake_post(url, **kw):
        sent.update(url=url, **kw)
        return httpx.Response(200, json={"id": "1"})
    monkeypatch.setattr(httpx, "post", fake_post)
    build_notifier({"type": "email"}).send(Message("Tickets open", ["x"], url="http://u"))
    assert sent["url"] == "https://api.resend.com/emails" and sent["json"]["to"] == ["a@example.com", "b@example.com"]
    assert sent["headers"]["Authorization"] == "Bearer re_secret" and sent["json"]["subject"] == "Tickets open"
    monkeypatch.delenv("RESEND_API_KEY")
    with pytest.raises(ValueError):
        build_notifier({"type": "email"})


def test_heartbeat_timing_and_message(tmp_path):
    st = State(str(tmp_path / "s.json"))
    assert not runner.heartbeat_due(st, 24, now=1000)            # first call only starts the clock
    assert not runner.heartbeat_due(st, 24, now=1000 + 23 * 3600)
    assert runner.heartbeat_due(st, 24, now=1000 + 24 * 3600)
    assert not runner.heartbeat_due(st, 0, now=10**9)             # 0 = off
    m = runner.heartbeat_message([{"watch": "w", "movie": "Dune", "shows": 12, "failed": ["district"]}], False, 180)
    body = " ".join(m.lines)
    assert "still watching" in m.title and "Dune: 12 matching shows" in body and "district failing" in body
    assert "Paused" in runner.heartbeat_message([], True, 180).lines[0]


def test_run_once_fills_report(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "get_provider", lambda name: FakeProvider([show()]))
    rep = []
    w = Watch("w", "Dune", "c", providers=["district"])
    runner.run_once(Config(Settings(), [{"type": "console"}], [w]), [], State(str(tmp_path / "s.json")),
                    client=object(), dry_run=True, report=rep)
    assert rep == [{"watch": "w", "movie": "Dune", "shows": 1, "failed": []}]
