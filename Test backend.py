"""Backend API tests. External services (OSRM, Nominatim, AI) are replaced with fakes.
Run:  python -m unittest discover tests -v"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
_tmp = tempfile.mkdtemp()
os.environ["PORT"] = "5000"

import config  # noqa: E402
config.Config.DATABASE = os.path.join(_tmp, "test.db")
import app as app_module  # noqa: E402
import ai  # noqa: E402
import routing  # noqa: E402

H = {"X-Requested-With": "RouteWise"}

PTS = {  # start + 4 stops laid out on a line, deliberately entered in a bad order
    "start": {"lat": 33.70, "lon": 73.00, "label": "Home"},
    "stops": [
        {"lat": 33.70, "lon": 73.40, "label": "Far"},
        {"lat": 33.70, "lon": 73.10, "label": "Near"},
        {"lat": 33.70, "lon": 73.30, "label": "Mid-far"},
        {"lat": 33.70, "lon": 73.20, "label": "Mid"},
    ],
}


def fake_matrix(points):
    n = len(points)
    d = [[abs(points[i]["lon"] - points[j]["lon"]) * 100 for j in range(n)] for i in range(n)]
    t = [[v * 1.5 for v in row] for row in d]
    return d, t, routing.OSRM_SOURCE


def fake_route(points):
    km = sum(abs(a["lon"] - b["lon"]) * 100 for a, b in zip(points, points[1:]))
    return {"distance_km": km, "duration_min": km * 1.5, "geometry": [[p["lon"], p["lat"]] for p in points],
            "legs": [], "source": routing.OSRM_SOURCE}


class BackendTests(unittest.TestCase):
    def setUp(self):
        app_module.app.config["TESTING"] = True
        app_module._rate.clear()
        self.c = app_module.app.test_client()

    def register(self, email="a@b.com"):
        return self.c.post("/api/auth/register", json={"name": "Ali Khan", "email": email, "password": "password123"}, headers=H)

    # ---- auth
    def test_csrf_header_required(self):
        r = self.c.post("/api/auth/login", json={"email": "x@y.com", "password": "x"})
        self.assertEqual(r.status_code, 400)

    def test_register_login_logout_flow(self):
        r = self.register("flow@test.com")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.get_json()["vehicle"]["kmpl"], 14.0)
        self.assertEqual(self.c.get("/api/auth/me").get_json()["user"]["email"], "flow@test.com")
        self.c.post("/api/auth/logout", headers=H)
        self.assertIsNone(self.c.get("/api/auth/me").get_json()["user"])
        bad = self.c.post("/api/auth/login", json={"email": "flow@test.com", "password": "wrongpass"}, headers=H)
        self.assertEqual(bad.status_code, 401)
        ok = self.c.post("/api/auth/login", json={"email": "FLOW@test.com", "password": "password123"}, headers=H)
        self.assertEqual(ok.status_code, 200)

    def test_register_validation_and_duplicate(self):
        self.assertEqual(self.c.post("/api/auth/register", json={"name": "A", "email": "bad", "password": "short"}, headers=H).status_code, 400)
        self.register("dup@test.com")
        self.assertEqual(self.register("dup@test.com").status_code, 409)

    def test_password_is_hashed(self):
        self.register("hash@test.com")
        with app_module.app.app_context():
            row = app_module.get_db().execute("SELECT password_hash FROM users WHERE email='hash@test.com'").fetchone()
        self.assertNotIn("password123", row["password_hash"])
        self.assertTrue(row["password_hash"].startswith("pbkdf2:"))

    def test_login_rate_limit(self):
        codes = [self.c.post("/api/auth/login", json={"email": "n@n.com", "password": "x"}, headers=H).status_code for _ in range(14)]
        self.assertIn(429, codes)

    def test_profile_update(self):
        self.register("prof@test.com")
        r = self.c.put("/api/profile", json={"name": "Ali Raza", "vehicle_name": "Civic", "kmpl": 12, "price": 270}, headers=H)
        self.assertEqual(r.status_code, 200)
        v = r.get_json()["vehicle"]
        self.assertEqual((v["name"], v["kmpl"], v["price"]), ("Civic", 12, 270))
        self.assertEqual(self.c.put("/api/profile", json={"name": "Ali", "kmpl": 0, "price": 1}, headers=H).status_code, 400)

    def test_saved_locations(self):
        self.register("loc@test.com")
        r = self.c.post("/api/locations", json={"label": "Home", "lat": 33.7, "lon": 73.0, "address": "F-8"}, headers=H)
        self.assertEqual(r.status_code, 201)
        self.assertEqual(len(self.c.get("/api/locations").get_json()["locations"]), 1)
        self.c.delete(f"/api/locations/{r.get_json()['id']}", headers=H)
        self.assertEqual(self.c.get("/api/locations").get_json()["locations"], [])

    # ---- planning / optimisation / fuel
    @mock.patch.object(routing, "road_route", side_effect=fake_route)
    def test_route_and_fuel(self, _m):
        r = self.c.post("/api/route", json={"start": PTS["start"], "stops": PTS["stops"][:1], "kmpl": 10, "price": 200}, headers=H)
        d = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertAlmostEqual(d["distance_km"], 40.0)
        self.assertAlmostEqual(d["fuel_litres"], 4.0)
        self.assertAlmostEqual(d["fuel_cost"], 800.0)

    @mock.patch.object(routing, "road_route", side_effect=fake_route)
    def test_route_round_trip_doubles(self, _m):
        r = self.c.post("/api/route", json={"start": PTS["start"], "stops": PTS["stops"][:1], "return_to_start": True}, headers=H)
        self.assertAlmostEqual(r.get_json()["distance_km"], 80.0)

    @mock.patch.object(routing, "road_matrix", side_effect=fake_matrix)
    def test_optimize_finds_sorted_order(self, _m):
        r = self.c.post("/api/optimize", json={"start": PTS["start"], "stops": PTS["stops"], "kmpl": 10, "price": 100}, headers=H)
        d = r.get_json()
        self.assertEqual(r.status_code, 200)
        opts = {o["key"]: o for o in d["options"]}
        self.assertEqual(opts["distance"]["order"], [1, 3, 2, 0])      # Near, Mid, Mid-far, Far
        self.assertAlmostEqual(opts["distance"]["distance_km"], 40.0)
        self.assertAlmostEqual(opts["original"]["distance_km"], 40 + 30 + 20 + 10)  # 0->.4, .4->.1, .1->.3, .3->.2
        self.assertLess(opts["distance"]["fuel_cost"], opts["original"]["fuel_cost"])
        self.assertFalse(opts["distance"]["same_as_original"])

    @mock.patch.object(routing, "road_matrix", side_effect=fake_matrix)
    def test_optimize_respects_fixed_stop(self, _m):
        stops = [dict(s) for s in PTS["stops"]]
        stops[0]["fixed"] = True  # "Far" must stay first
        d = self.c.post("/api/optimize", json={"start": PTS["start"], "stops": stops}, headers=H).get_json()
        for o in d["options"]:
            self.assertEqual(o["order"][0], 0)

    @mock.patch.object(routing, "road_matrix", side_effect=fake_matrix)
    def test_optimize_validation(self, _m):
        self.assertEqual(self.c.post("/api/optimize", json={"start": PTS["start"], "stops": PTS["stops"][:1]}, headers=H).status_code, 400)
        self.assertEqual(self.c.post("/api/optimize", json={"start": PTS["start"], "stops": PTS["stops"] * 3}, headers=H).status_code, 400)
        bad = [{"lat": 999, "lon": 0}, {"lat": 1, "lon": 1}]
        self.assertEqual(self.c.post("/api/optimize", json={"start": PTS["start"], "stops": bad}, headers=H).status_code, 400)

    def test_haversine_fallback_when_osrm_down(self):
        import requests
        routing._cache.clear()
        with mock.patch.object(routing._session, "get", side_effect=requests.ConnectionError("down")):
            dist, dur, src = routing.road_matrix([PTS["start"], PTS["stops"][1]])
            self.assertEqual(src, routing.FALLBACK_SOURCE)
            self.assertGreater(dist[0][1], 0)
            r = routing.road_route([PTS["start"], PTS["stops"][1]])
            self.assertEqual(r["source"], routing.FALLBACK_SOURCE)

    def test_osrm_response_parsing(self):
        routing._cache.clear()
        fake = mock.Mock(status_code=200)
        fake.json.return_value = {"code": "Ok", "durations": [[0, 600], [600, 0]], "distances": [[0, 5000], [5000, 0]]}
        with mock.patch.object(routing._session, "get", return_value=fake):
            dist, dur, src = routing.road_matrix([PTS["start"], PTS["stops"][0]])
        self.assertEqual((dist[0][1], dur[0][1], src), (5.0, 10.0, routing.OSRM_SOURCE))

    @mock.patch.object(routing, "geocode", return_value=[{"label": "F-10 Markaz", "address": "x", "lat": 33.69, "lon": 73.01}])
    def test_geocode_endpoint(self, _m):
        self.assertEqual(self.c.get("/api/geocode?q=F-10").get_json()["results"][0]["label"], "F-10 Markaz")
        self.assertEqual(self.c.get("/api/geocode?q=").status_code, 400)

    # ---- journeys / analytics
    def journey_body(self, **extra):
        stops = [dict(s, original_no=i + 1) for i, s in enumerate(PTS["stops"])]
        data = {"title": "Test trip", "start": PTS["start"], "stops": stops, "distance_km": 40, "duration_min": 60,
                "original_distance_km": 100, "original_duration_min": 150, "kmpl": 10, "price": 200, "objective": "distance"}
        data.update(extra)
        return data

    def test_journey_lifecycle_and_privacy(self):
        self.register("j1@test.com")
        r = self.c.post("/api/journeys", json=self.journey_body(), headers=H)
        self.assertEqual(r.status_code, 201)
        jid = r.get_json()["id"]
        j = self.c.get(f"/api/journeys/{jid}").get_json()
        self.assertEqual(len(j["stops"]), 4)
        self.assertAlmostEqual(j["fuel_litres"], 4.0)       # recomputed on the server
        self.assertAlmostEqual(j["fuel_cost"], 800.0)
        # update (re-save) keeps a single journey
        self.assertEqual(self.c.put(f"/api/journeys/{jid}", json=self.journey_body(distance_km=50), headers=H).status_code, 200)
        self.assertEqual(len(self.c.get("/api/journeys").get_json()["journeys"]), 1)
        self.assertAlmostEqual(self.c.get(f"/api/journeys/{jid}").get_json()["fuel_litres"], 5.0)
        # status + notes
        self.c.patch(f"/api/journeys/{jid}", json={"status": "completed", "notes": "Done"}, headers=H)
        j = self.c.get(f"/api/journeys/{jid}").get_json()
        self.assertEqual((j["status"], j["notes"]), ("completed", "Done"))
        self.assertIsNotNone(j["completed_at"])
        # search
        self.assertEqual(len(self.c.get("/api/journeys?q=Mid-far").get_json()["journeys"]), 1)
        self.assertEqual(len(self.c.get("/api/journeys?q=zzz").get_json()["journeys"]), 0)
        # another user cannot see, change or delete it
        other = app_module.app.test_client()
        other.post("/api/auth/register", json={"name": "Other User", "email": "j2@test.com", "password": "password123"}, headers=H)
        self.assertEqual(other.get(f"/api/journeys/{jid}").status_code, 404)
        self.assertEqual(other.patch(f"/api/journeys/{jid}", json={"notes": "x"}, headers=H).status_code, 404)
        other.delete(f"/api/journeys/{jid}", headers=H)
        self.assertEqual(self.c.get(f"/api/journeys/{jid}").status_code, 200)
        self.assertEqual(other.get(f"/report/{jid}").status_code, 404)
        # analytics
        a = self.c.get("/api/analytics").get_json()
        self.assertEqual(a["totals"]["journeys"], 1)
        self.assertEqual(a["totals"]["completed"], 1)
        self.assertAlmostEqual(a["totals"]["km_saved"], 50.0)
        self.assertEqual(len(a["monthly"]), 1)
        # export + report
        csv_resp = self.c.get("/api/journeys/export.csv")
        self.assertIn("Test trip", csv_resp.get_data(as_text=True))
        self.assertEqual(self.c.get(f"/report/{jid}").status_code, 200)
        month = a["monthly"][0]["month"]
        self.assertEqual(self.c.get(f"/report/month/{month}").status_code, 200)
        # delete cascades
        self.c.delete(f"/api/journeys/{jid}", headers=H)
        self.assertEqual(self.c.get("/api/journeys").get_json()["journeys"], [])
        with app_module.app.app_context():
            left = app_module.get_db().execute("SELECT COUNT(*) FROM route_stops WHERE route_id=?", (jid,)).fetchone()[0]
        self.assertEqual(left, 0)

    def test_journeys_require_login(self):
        self.assertEqual(self.c.get("/api/journeys").status_code, 401)
        self.assertEqual(self.c.post("/api/journeys", json=self.journey_body(), headers=H).status_code, 401)

    def test_report_escapes_html(self):
        self.register("xss@test.com")
        body = self.journey_body(title="<script>alert(1)</script>")
        jid = self.c.post("/api/journeys", json=body, headers=H).get_json()["id"]
        html = self.c.get(f"/report/{jid}").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_csv_formula_injection_guard(self):
        self.assertEqual(app_module._csv_safe("=1+1"), "'=1+1")

    # ---- AI
    def test_assistant_fallback_without_key(self):
        with mock.patch.object(config.Config, "GEMINI_API_KEY", ""), mock.patch.object(config.Config, "GROQ_API_KEY", ""):
            ctx = {"start": "Home", "stops": ["A", "B"], "distance_km": 37.9, "duration_min": 46, "fuel_litres": 2.7, "fuel_cost": 717,
                   "kmpl": 14, "fuel_price": 265}
            d = self.c.post("/api/assistant", json={"question": "What will fuel cost?", "context": ctx}, headers=H).get_json()
        self.assertEqual(d["provider"], "Calculated guidance")
        self.assertIn("717", d["answer"])
        self.assertIsNotNone(d["notice"])

    def test_gemini_request_shape(self):
        fake = mock.Mock(status_code=200)
        fake.json.return_value = {"candidates": [{"content": {"parts": [{"text": "Hello from Gemini"}]}}]}
        with mock.patch.object(config.Config, "GEMINI_API_KEY", "TESTKEY"), mock.patch.object(config.Config, "AI_PROVIDER", "auto"), \
             mock.patch("ai.requests.post", return_value=fake) as post:
            ans, provider, notice = ai.ask("Explain my route", {"stops": ["A"], "start": "Home"}, [{"role": "assistant", "text": "hi"}, {"role": "user", "text": "yo"}])
        self.assertEqual(ans, "Hello from Gemini")
        self.assertIsNone(notice)
        _, kwargs = post.call_args
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "TESTKEY")
        payload = kwargs["json"]
        self.assertEqual(payload["contents"][0]["role"], "user")           # must start with user
        self.assertEqual(payload["contents"][-1]["parts"][0]["text"], "Explain my route")
        self.assertIn("systemInstruction", payload)

    def test_groq_request_shape(self):
        fake = mock.Mock(status_code=200)
        fake.json.return_value = {"choices": [{"message": {"content": "Hello from Groq"}}]}
        with mock.patch.object(config.Config, "GEMINI_API_KEY", ""), mock.patch.object(config.Config, "GROQ_API_KEY", "GKEY"), \
             mock.patch.object(config.Config, "AI_PROVIDER", "auto"), mock.patch("ai.requests.post", return_value=fake) as post:
            ans, provider, _ = ai.ask("hi", {}, [])
        self.assertEqual(ans, "Hello from Groq")
        self.assertTrue(provider.startswith("Groq"))
        _, kwargs = post.call_args
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer GKEY")
        self.assertEqual(kwargs["json"]["messages"][0]["role"], "system")

    def test_ai_failure_falls_back_and_hides_key(self):
        fake = mock.Mock(status_code=403)
        with mock.patch.object(config.Config, "GEMINI_API_KEY", "SECRETKEY123"), mock.patch.object(config.Config, "AI_PROVIDER", "gemini"), \
             mock.patch("ai.requests.post", return_value=fake):
            ans, provider, notice = ai.ask("fuel?", {"stops": ["A"], "start": "H"}, [])
        self.assertEqual(provider, "Calculated guidance")
        self.assertNotIn("SECRETKEY123", (notice or "") + ans)

    def test_assistant_saves_recommendation_for_owned_journey(self):
        self.register("ai@test.com")
        jid = self.c.post("/api/journeys", json=self.journey_body(), headers=H).get_json()["id"]
        with mock.patch.object(config.Config, "GEMINI_API_KEY", ""), mock.patch.object(config.Config, "GROQ_API_KEY", ""):
            self.c.post("/api/assistant", json={"question": "Explain my route", "context": {"stops": ["A"]}, "journey_id": jid}, headers=H)
        self.assertEqual(len(self.c.get(f"/api/journeys/{jid}").get_json()["ai_recommendations"]), 1)

    def test_static_index_served(self):
        self.assertEqual(self.c.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
