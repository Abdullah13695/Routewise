"""
RouteWise AI - Smart Route Optimisation and Travel Planning System
Flask backend: authentication, route planning, optimisation, fuel estimates,
AI assistant, journey history and analytics.

Run:  python app.py      then open http://127.0.0.1:5000
"""
import csv
import io
import re
import threading
import time
import webbrowser
from datetime import datetime
from functools import wraps

from flask import (Flask, Response, abort, g, jsonify, render_template_string,
                   request, send_from_directory, session)
from werkzeug.security import check_password_hash, generate_password_hash

import ai
import optimizer
import routing
from config import Config
from db import get_db, init_db

app = Flask(__name__, static_folder="static", static_url_path="/static")
app.config.from_object(Config)
app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
app.json.sort_keys = False
init_db(app)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ----------------------------------------------------------------- helpers
class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


@app.errorhandler(ApiError)
def handle_api_error(err):
    return jsonify({"error": err.message}), err.status


@app.errorhandler(routing.ServiceError)
def handle_service_error(err):
    return jsonify({"error": str(err)}), 503


@app.errorhandler(404)
def handle_404(_err):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found."}), 404
    return "Page not found", 404


@app.errorhandler(413)
def handle_413(_err):
    return jsonify({"error": "Request is too large."}), 413


@app.errorhandler(500)
def handle_500(_err):
    return jsonify({"error": "Something went wrong on the server. Please try again."}), 500


@app.before_request
def protect_api():
    # CSRF protection: browsers cannot add this custom header on cross-site requests.
    if request.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("X-Requested-With") != "RouteWise":
            return jsonify({"error": "Invalid request."}), 400


@app.after_request
def security_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "SAMEORIGIN"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if request.path.startswith("/api/"):
     resp.headers["Cache-Control"] = "no-store"
    return resp


_rate = {}
_rate_lock = threading.Lock()


def rate_limit(name, limit, window):
    """Very small in-memory limiter (per IP) for login/register/assistant calls."""
    key = (name, request.remote_addr)
    now = time.time()
    with _rate_lock:
        hits = [t for t in _rate.get(key, []) if now - t < window]
        if len(hits) >= limit:
            raise ApiError("Too many attempts. Please wait a minute and try again.", 429)
        hits.append(now)
        _rate[key] = hits


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Invalid request data.")
    return data


def num(value, name, minimum=None, maximum=None):
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise ApiError(f"{name} must be a number.")
    if x != x or x in (float("inf"), float("-inf")):
        raise ApiError(f"{name} must be a valid number.")
    if minimum is not None and x < minimum:
        raise ApiError(f"{name} must be at least {minimum}.")
    if maximum is not None and x > maximum:
        raise ApiError(f"{name} must be at most {maximum}.")
    return x


def text(value, name, maximum, required=True):
    value = re.sub(r"\s+", " ", str(value or "")).strip()
    if required and not value:
        raise ApiError(f"{name} is required.")
    if len(value) > maximum:
        raise ApiError(f"{name} is too long (max {maximum} characters).")
    return value


def point(raw, name="Location"):
    if not isinstance(raw, dict):
        raise ApiError(f"{name} is missing.")
    return {
        "lat": num(raw.get("lat"), f"{name} latitude", -90, 90),
        "lon": num(raw.get("lon"), f"{name} longitude", -180, 180),
        "label": text(raw.get("label", ""), f"{name} name", 190, required=False) or name,
        "address": text(raw.get("address", ""), f"{name} address", 255, required=False),
        "fixed": bool(raw.get("fixed")),
    }


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("uid"):
            raise ApiError("Please sign in to continue.", 401)
        return fn(*args, **kwargs)
    return wrapper


def current_user():
    uid = session.get("uid")
    if not uid:
        return None
    row = get_db().execute("SELECT id, full_name, email FROM users WHERE id = ?", (uid,)).fetchone()
    if row is None:
        session.clear()
    return row


def get_vehicle(user_id):
    db = get_db()
    row = db.execute("SELECT * FROM vehicles WHERE user_id = ? ORDER BY is_default DESC, id LIMIT 1", (user_id,)).fetchone()
    if row is None:
        db.execute("INSERT INTO vehicles (user_id, name, fuel_efficiency_kmpl, fuel_price_per_litre) VALUES (?,?,?,?)",
                   (user_id, "My car", Config.DEFAULT_KMPL, Config.DEFAULT_FUEL_PRICE))
        db.commit()
        row = db.execute("SELECT * FROM vehicles WHERE user_id = ? ORDER BY id LIMIT 1", (user_id,)).fetchone()
    return row


def fuel_numbers(distance_km, kmpl, price):
    litres = distance_km / kmpl if kmpl > 0 else 0.0
    return litres, litres * price


def profile_payload(user):
    veh = get_vehicle(user["id"])
    return {
        "user": {"id": user["id"], "name": user["full_name"], "email": user["email"]},
        "vehicle": {"name": veh["name"], "kmpl": veh["fuel_efficiency_kmpl"], "price": veh["fuel_price_per_litre"]},
    }


# -------------------------------------------------------------------- pages
@app.route("/")
def index():
    resp = send_from_directory(app.static_folder, "index.html")
    resp.headers["Cache-Control"] = "no-store"
    return resp


# --------------------------------------------------------------- Module 1: auth
@app.post("/api/auth/register")
def register():
    rate_limit("auth", 12, 300)
    data = body()
    name = text(data.get("name"), "Name", 80)
    email = text(data.get("email"), "Email", 190).lower()
    password = str(data.get("password") or "")
    if len(name) < 2:
        raise ApiError("Please enter your full name.")
    if not EMAIL_RE.match(email):
        raise ApiError("Please enter a valid email address.")
    if len(password) < 8:
        raise ApiError("Password must be at least 8 characters.")
    if len(password) > 128:
        raise ApiError("Password is too long.")
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise ApiError("An account with this email already exists. Try signing in.", 409)
    cur = db.execute("INSERT INTO users (full_name, email, password_hash) VALUES (?,?,?)",
                     (name, email, generate_password_hash(password, method="pbkdf2:sha256")))
    uid = cur.lastrowid
    vehicle = data.get("vehicle") if isinstance(data.get("vehicle"), dict) else {}
    kmpl = Config.DEFAULT_KMPL
    price = Config.DEFAULT_FUEL_PRICE
    try:
        kmpl = num(vehicle.get("kmpl", kmpl), "Fuel efficiency", 1, 100)
        price = num(vehicle.get("price", price), "Fuel price", 0, 100000)
    except ApiError:
        kmpl, price = Config.DEFAULT_KMPL, Config.DEFAULT_FUEL_PRICE
    db.execute("INSERT INTO vehicles (user_id, name, fuel_efficiency_kmpl, fuel_price_per_litre) VALUES (?,?,?,?)",
               (uid, "My car", kmpl, price))
    db.commit()
    session.clear()
    session.permanent = True
    session["uid"] = uid
    return jsonify(profile_payload(current_user())), 201


@app.post("/api/auth/login")
def login():
    rate_limit("auth", 12, 300)
    data = body()
    email = str(data.get("email") or "").strip().lower()
    password = str(data.get("password") or "")
    row = get_db().execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if row is None or not check_password_hash(row["password_hash"], password):
        raise ApiError("Incorrect email or password.", 401)
    session.clear()
    session.permanent = True
    session["uid"] = row["id"]
    return jsonify(profile_payload(current_user()))


@app.post("/api/auth/logout")
def logout():
    session.clear()
    return jsonify({"ok": True})


@app.get("/api/auth/me")
def me():
    user = current_user()
    status = ai.active_provider()
    ai_info = {"provider": status, "model": {"gemini": Config.GEMINI_MODEL, "groq": Config.GROQ_MODEL}.get(status)}
    if user is None:
        return jsonify({"user": None, "ai": ai_info})
    payload = profile_payload(user)
    payload["ai"] = ai_info
    return jsonify(payload)


@app.put("/api/profile")
@login_required
def update_profile():
    data = body()
    name = text(data.get("name"), "Name", 80)
    if len(name) < 2:
        raise ApiError("Please enter your full name.")
    vehicle_name = text(data.get("vehicle_name") or "My car", "Vehicle name", 80)
    kmpl = num(data.get("kmpl"), "Fuel efficiency", 1, 100)
    price = num(data.get("price"), "Fuel price", 0, 100000)
    db = get_db()
    uid = session["uid"]
    veh = get_vehicle(uid)
    db.execute("UPDATE users SET full_name = ? WHERE id = ?", (name, uid))
    db.execute("UPDATE vehicles SET name = ?, fuel_efficiency_kmpl = ?, fuel_price_per_litre = ? WHERE id = ?",
               (vehicle_name, kmpl, price, veh["id"]))
    db.commit()
    return jsonify(profile_payload(current_user()))


@app.get("/api/locations")
@login_required
def list_locations():
    rows = get_db().execute("SELECT id, label, address, latitude AS lat, longitude AS lon FROM locations "
                            "WHERE user_id = ? ORDER BY label COLLATE NOCASE", (session["uid"],)).fetchall()
    return jsonify({"locations": [dict(r) for r in rows]})


@app.post("/api/locations")
@login_required
def add_location():
    data = body()
    p = point(data, "Place")
    label = text(data.get("label"), "Label", 80)
    db = get_db()
    count = db.execute("SELECT COUNT(*) FROM locations WHERE user_id = ?", (session["uid"],)).fetchone()[0]
    if count >= 30:
        raise ApiError("You can save up to 30 places. Remove one first.")
    cur = db.execute("INSERT INTO locations (user_id, label, address, latitude, longitude) VALUES (?,?,?,?,?)",
                     (session["uid"], label, p["address"], p["lat"], p["lon"]))
    db.commit()
    return jsonify({"id": cur.lastrowid, "label": label, "address": p["address"], "lat": p["lat"], "lon": p["lon"]}), 201


@app.delete("/api/locations/<int:loc_id>")
@login_required
def delete_location(loc_id):
    db = get_db()
    db.execute("DELETE FROM locations WHERE id = ? AND user_id = ?", (loc_id, session["uid"]))
    db.commit()
    return jsonify({"ok": True})


# ---------------------------------------------------- Module 2: planning
@app.get("/api/geocode")
def geocode():
    rate_limit("geo", 40, 60)
    q = text(request.args.get("q"), "Search", 120)
    return jsonify({"results": routing.geocode(q)})


@app.get("/api/reverse")
def reverse():
    rate_limit("geo", 40, 60)
    lat = num(request.args.get("lat"), "Latitude", -90, 90)
    lon = num(request.args.get("lon"), "Longitude", -180, 180)
    return jsonify(routing.reverse_geocode(lat, lon))


def _plan_points(data):
    start = point(data.get("start"), "Starting point")
    stops_raw = data.get("stops")
    if not isinstance(stops_raw, list) or not stops_raw:
        raise ApiError("Add at least one destination.")
    if len(stops_raw) > Config.MAX_STOPS:
        raise ApiError(f"You can add up to {Config.MAX_STOPS} stops.")
    stops = [point(s, f"Stop {i + 1}") for i, s in enumerate(stops_raw)]
    return start, stops


def _fuel_inputs(data):
    kmpl = num(data.get("kmpl", Config.DEFAULT_KMPL), "Fuel efficiency", 1, 100)
    price = num(data.get("price", Config.DEFAULT_FUEL_PRICE), "Fuel price", 0, 100000)
    return kmpl, price


@app.post("/api/route")
def route():
    data = body()
    start, stops = _plan_points(data)
    kmpl, price = _fuel_inputs(data)
    return_to_start = bool(data.get("return_to_start"))
    pts = [start] + stops + ([start] if return_to_start else [])
    result = routing.road_route(pts)
    litres, cost = fuel_numbers(result["distance_km"], kmpl, price)
    result.update({"fuel_litres": litres, "fuel_cost": cost})
    return jsonify(result)


# ----------------------------------------- Module 3 + 4: optimisation & fuel
@app.post("/api/optimize")
def optimize_route():
    data = body()
    start, stops = _plan_points(data)
    if len(stops) < 2:
        raise ApiError("Add at least two destinations to compare visiting orders.")
    kmpl, price = _fuel_inputs(data)
    objective = "time" if data.get("objective") == "time" else "distance"
    return_to_start = bool(data.get("return_to_start"))
    n = len(stops)
    dist, dur, source = routing.road_matrix([start] + stops)
    original = list(range(1, n + 1))
    fixed = {i + 1 for i, s in enumerate(stops) if s["fixed"]}

    def totals(order):
        d = optimizer.order_cost(order, dist, return_to_start)
        t = optimizer.order_cost(order, dur, return_to_start)
        litres, cost = fuel_numbers(d, kmpl, price)
        return d, t, litres, cost

    def make_option(key, label, order, method):
        d, t, litres, cost = totals(order)
        return {"key": key, "label": label, "order": [i - 1 for i in order], "method": method,
                "distance_km": d, "duration_min": t, "fuel_litres": litres, "fuel_cost": cost,
                "same_as_original": order == original}

    res_dist = optimizer.optimize(dist, original, fixed, return_to_start)
    res_time = optimizer.optimize(dur, original, fixed, return_to_start)
    options = [
        make_option("original", "Original order", original, "original"),
        make_option("distance", "Shortest distance", res_dist["order"], res_dist["method"]),
        make_option("time", "Fastest time", res_time["order"], res_time["method"]),
    ]
    chosen = res_dist if objective == "distance" else res_time
    return jsonify({
        "source": source,
        "objective": objective,
        "recommended": objective,
        "options": options,
        "algorithms": {
            "method_used": chosen["method"],
            "original_cost": chosen["original_cost"],
            "nearest_neighbor_cost": chosen["nearest_neighbor_cost"],
            "two_opt_cost": chosen["two_opt_cost"],
            "exact_cost": chosen["exact_cost"],
            "exact_used": chosen["exact_used"],
            "unit": "km" if objective == "distance" else "min",
        },
        "fixed_count": len(fixed),
    })


# ------------------------------------------------------ Module 5: AI assistant
@app.post("/api/assistant")
def assistant():
    rate_limit("ai", 20, 60)
    data = body()
    question = text(data.get("question"), "Question", 1000)
    history = data.get("history") if isinstance(data.get("history"), list) else []
    history = [h for h in history if isinstance(h, dict)]
    answer, provider, notice = ai.ask(question, data.get("context"), history)
    journey_id = data.get("journey_id")
    if session.get("uid") and isinstance(journey_id, int):
        db = get_db()
        owned = db.execute("SELECT 1 FROM routes WHERE id = ? AND user_id = ?", (journey_id, session["uid"])).fetchone()
        if owned:
            db.execute("INSERT INTO ai_recommendations (user_id, route_id, question, response, provider) VALUES (?,?,?,?,?)",
                       (session["uid"], journey_id, question[:1000], answer[:4000], provider))
            db.commit()
    return jsonify({"answer": answer, "provider": provider, "notice": notice})


# ----------------------------------------------- Module 6: history & analytics
def _read_journey_body(data):
    start = point(data.get("start"), "Starting point")
    stops_raw = data.get("stops")
    if not isinstance(stops_raw, list) or not (1 <= len(stops_raw) <= Config.MAX_STOPS):
        raise ApiError(f"A journey needs 1 to {Config.MAX_STOPS} stops.")
    stops = []
    for i, s in enumerate(stops_raw):
        p = point(s, f"Stop {i + 1}")
        p["original_no"] = int(num(s.get("original_no", i + 1), "Original position", 1, 99))
        stops.append(p)
    kmpl, price = _fuel_inputs(data)
    distance = num(data.get("distance_km"), "Distance", 0, 100000)
    duration = num(data.get("duration_min"), "Duration", 0, 1000000)
    orig_d = data.get("original_distance_km")
    orig_t = data.get("original_duration_min")
    orig_d = num(orig_d, "Original distance", 0, 100000) if orig_d not in (None, "") else None
    orig_t = num(orig_t, "Original duration", 0, 1000000) if orig_t not in (None, "") else None
    litres, cost = fuel_numbers(distance, kmpl, price)
    title = text(data.get("title") or f"{start['label']} → {stops[-1]['label']}", "Title", 150)
    return {
        "title": title, "start": start, "stops": stops, "kmpl": kmpl, "price": price,
        "distance": distance, "duration": duration, "orig_d": orig_d, "orig_t": orig_t,
        "litres": litres, "cost": cost,
        "return_to_start": 1 if data.get("return_to_start") else 0,
        "objective": "time" if data.get("objective") == "time" else "distance",
        "source": text(data.get("source") or routing.OSRM_SOURCE, "Source", 80),
    }


def _write_stops(db, route_id, stops):
    for seq, s in enumerate(stops, start=1):
        db.execute("INSERT INTO route_stops (route_id, sequence_no, original_no, label, address, latitude, longitude, is_fixed) "
                   "VALUES (?,?,?,?,?,?,?,?)",
                   (route_id, seq, s["original_no"], s["label"], s["address"], s["lat"], s["lon"], 1 if s["fixed"] else 0))


def _journey_summary(row):
    return {
        "id": row["id"], "title": row["title"], "status": row["status"], "notes": row["notes"] or "",
        "created_at": row["created_at"], "completed_at": row["completed_at"],
        "start": {"label": row["start_label"], "address": row["start_address"], "lat": row["start_lat"], "lon": row["start_lon"]},
        "return_to_start": bool(row["return_to_start"]), "objective": row["objective"],
        "distance_km": row["total_distance_km"], "duration_min": row["total_duration_min"],
        "original_distance_km": row["original_distance_km"], "original_duration_min": row["original_duration_min"],
        "kmpl": row["fuel_efficiency_kmpl"], "price": row["fuel_price_per_litre"],
        "fuel_litres": row["fuel_litres"], "fuel_cost": row["fuel_cost"], "source": row["data_source"],
    }


JOURNEY_SELECT = ("SELECT r.*, h.status, h.notes, h.completed_at FROM routes r "
                  "JOIN journey_history h ON h.route_id = r.id ")


def _attach_stops(db, journeys):
    if not journeys:
        return journeys
    ids = [j["id"] for j in journeys]
    marks = ",".join("?" * len(ids))
    rows = db.execute(f"SELECT route_id, sequence_no, original_no, label, address, latitude, longitude, is_fixed "
                      f"FROM route_stops WHERE route_id IN ({marks}) ORDER BY route_id, sequence_no", ids).fetchall()
    by_route = {}
    for r in rows:
        by_route.setdefault(r["route_id"], []).append({
            "label": r["label"], "address": r["address"], "lat": r["latitude"], "lon": r["longitude"],
            "fixed": bool(r["is_fixed"]), "original_no": r["original_no"]})
    for j in journeys:
        j["stops"] = by_route.get(j["id"], [])
    return journeys


@app.get("/api/journeys")
@login_required
def list_journeys():
    q = (request.args.get("q") or "").strip()[:80]
    db = get_db()
    sql = JOURNEY_SELECT + "WHERE r.user_id = ? "
    args = [session["uid"]]
    if q:
        sql += ("AND (r.title LIKE ? OR r.start_label LIKE ? OR EXISTS "
                "(SELECT 1 FROM route_stops s WHERE s.route_id = r.id AND s.label LIKE ?)) ")
        like = f"%{q}%"
        args += [like, like, like]
    sql += "ORDER BY r.created_at DESC, r.id DESC"
    journeys = [_journey_summary(r) for r in db.execute(sql, args).fetchall()]
    return jsonify({"journeys": _attach_stops(db, journeys)})


@app.get("/api/journeys/<int:jid>")
@login_required
def get_journey(jid):
    db = get_db()
    row = db.execute(JOURNEY_SELECT + "WHERE r.id = ? AND r.user_id = ?", (jid, session["uid"])).fetchone()
    if row is None:
        raise ApiError("Journey not found.", 404)
    journey = _attach_stops(db, [_journey_summary(row)])[0]
    recs = db.execute("SELECT question, response, provider, created_at FROM ai_recommendations "
                      "WHERE route_id = ? AND user_id = ? ORDER BY id DESC LIMIT 20", (jid, session["uid"])).fetchall()
    journey["ai_recommendations"] = [dict(r) for r in recs]
    return jsonify(journey)


@app.post("/api/journeys")
@login_required
def create_journey():
    j = _read_journey_body(body())
    db = get_db()
    count = db.execute("SELECT COUNT(*) FROM routes WHERE user_id = ?", (session["uid"],)).fetchone()[0]
    if count >= 500:
        raise ApiError("Journey limit reached. Delete older journeys first.")
    try:
        cur = db.execute(
            "INSERT INTO routes (user_id, title, start_label, start_address, start_lat, start_lon, return_to_start, objective, "
            "total_distance_km, total_duration_min, original_distance_km, original_duration_min, fuel_efficiency_kmpl, "
            "fuel_price_per_litre, fuel_litres, fuel_cost, data_source) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (session["uid"], j["title"], j["start"]["label"], j["start"]["address"], j["start"]["lat"], j["start"]["lon"],
             j["return_to_start"], j["objective"], j["distance"], j["duration"], j["orig_d"], j["orig_t"],
             j["kmpl"], j["price"], j["litres"], j["cost"], j["source"]))
        rid = cur.lastrowid
        _write_stops(db, rid, j["stops"])
        db.execute("INSERT INTO journey_history (route_id, user_id, status) VALUES (?,?, 'planned')", (rid, session["uid"]))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify({"id": rid}), 201


@app.put("/api/journeys/<int:jid>")
@login_required
def update_journey(jid):
    j = _read_journey_body(body())
    db = get_db()
    if not db.execute("SELECT 1 FROM routes WHERE id = ? AND user_id = ?", (jid, session["uid"])).fetchone():
        raise ApiError("Journey not found.", 404)
    try:
        db.execute(
            "UPDATE routes SET title=?, start_label=?, start_address=?, start_lat=?, start_lon=?, return_to_start=?, objective=?, "
            "total_distance_km=?, total_duration_min=?, original_distance_km=?, original_duration_min=?, fuel_efficiency_kmpl=?, "
            "fuel_price_per_litre=?, fuel_litres=?, fuel_cost=?, data_source=? WHERE id=? AND user_id=?",
            (j["title"], j["start"]["label"], j["start"]["address"], j["start"]["lat"], j["start"]["lon"], j["return_to_start"],
             j["objective"], j["distance"], j["duration"], j["orig_d"], j["orig_t"], j["kmpl"], j["price"], j["litres"],
             j["cost"], j["source"], jid, session["uid"]))
        db.execute("DELETE FROM route_stops WHERE route_id = ?", (jid,))
        _write_stops(db, jid, j["stops"])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify({"id": jid})


@app.patch("/api/journeys/<int:jid>")
@login_required
def patch_journey(jid):
    data = body()
    db = get_db()
    row = db.execute("SELECT 1 FROM routes WHERE id = ? AND user_id = ?", (jid, session["uid"])).fetchone()
    if row is None:
        raise ApiError("Journey not found.", 404)
    if "status" in data:
        if data["status"] not in ("planned", "completed"):
            raise ApiError("Invalid status.")
        completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S") if data["status"] == "completed" else None
        db.execute("UPDATE journey_history SET status = ?, completed_at = ? WHERE route_id = ?",
                   (data["status"], completed_at, jid))
    if "notes" in data:
        db.execute("UPDATE journey_history SET notes = ? WHERE route_id = ?", (text(data["notes"], "Notes", 1000, required=False), jid))
    if "title" in data:
        db.execute("UPDATE routes SET title = ? WHERE id = ?", (text(data["title"], "Title", 150), jid))
    db.commit()
    return jsonify({"ok": True})


@app.delete("/api/journeys/<int:jid>")
@login_required
def delete_journey(jid):
    db = get_db()
    db.execute("DELETE FROM routes WHERE id = ? AND user_id = ?", (jid, session["uid"]))
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/analytics")
@login_required
def analytics():
    db = get_db()
    uid = session["uid"]
    t = db.execute(
        "SELECT COUNT(*) AS journeys, COALESCE(SUM(r.total_distance_km),0) AS distance, COALESCE(SUM(r.total_duration_min),0) AS minutes, "
        "COALESCE(SUM(r.fuel_cost),0) AS cost, COALESCE(SUM(r.fuel_litres),0) AS litres, "
        "COALESCE(SUM(CASE WHEN h.status='completed' THEN 1 ELSE 0 END),0) AS completed, "
        "COALESCE(SUM(CASE WHEN r.original_distance_km IS NOT NULL AND r.original_distance_km > r.total_distance_km "
        "THEN r.original_distance_km - r.total_distance_km ELSE 0 END),0) AS km_saved "
        "FROM routes r JOIN journey_history h ON h.route_id = r.id WHERE r.user_id = ?", (uid,)).fetchone()
    monthly = db.execute(
        "SELECT strftime('%Y-%m', r.created_at) AS month, COUNT(*) AS journeys, SUM(r.total_distance_km) AS distance, "
        "SUM(r.total_duration_min) AS minutes, SUM(r.fuel_cost) AS cost, SUM(r.fuel_litres) AS litres "
        "FROM routes r WHERE r.user_id = ? GROUP BY month ORDER BY month DESC LIMIT 12", (uid,)).fetchall()
    return jsonify({"totals": dict(t), "monthly": [dict(m) for m in monthly]})


def _csv_safe(value):
    value = "" if value is None else str(value)
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value


@app.get("/api/journeys/export.csv")
@login_required
def export_csv():
    db = get_db()
    journeys = _attach_stops(db, [_journey_summary(r) for r in db.execute(
        JOURNEY_SELECT + "WHERE r.user_id = ? ORDER BY r.created_at DESC", (session["uid"],)).fetchall()])
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["ID", "Title", "Status", "Created", "Start", "Stops (in order)", "Distance km", "Duration min",
                "Original distance km", "Fuel litres", "Fuel cost Rs", "Km per litre", "Fuel price Rs/L", "Notes"])
    for j in journeys:
        w.writerow([j["id"], _csv_safe(j["title"]), j["status"], j["created_at"], _csv_safe(j["start"]["label"]),
                    _csv_safe(" > ".join(s["label"] for s in j["stops"])), round(j["distance_km"], 2),
                    round(j["duration_min"], 1), "" if j["original_distance_km"] is None else round(j["original_distance_km"], 2),
                    round(j["fuel_litres"], 2), round(j["fuel_cost"]), j["kmpl"], j["price"], _csv_safe(j["notes"])])
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=routewise-journeys.csv"})


REPORT_TEMPLATE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>{{ title }} - RouteWise AI report</title>
<style>
body{font-family:Segoe UI,Arial,sans-serif;color:#1d1b2e;max-width:820px;margin:32px auto;padding:0 20px}
h1{margin:0 0 4px}.muted{color:#6b6880}table{border-collapse:collapse;width:100%;margin:16px 0}
th,td{border:1px solid #dcd8ee;padding:8px 10px;text-align:left;font-size:14px}th{background:#f1eefc}
.btn{background:#6d4fd6;color:#fff;border:0;padding:10px 18px;border-radius:8px;cursor:pointer;font-size:14px}
@media print{.btn{display:none}}
</style></head><body>
<button class="btn" onclick="window.print()">Print / Save as PDF</button>
{% if journey %}
<h1>{{ journey.title }}</h1>
<p class="muted">RouteWise AI journey report · {{ journey.created_at }} · Status: {{ journey.status }}</p>
<table>
<tr><th>Starting point</th><td>{{ journey.start.label }}</td></tr>
<tr><th>Total distance</th><td>{{ '%.1f'|format(journey.distance_km) }} km</td></tr>
<tr><th>Driving time</th><td>{{ journey.duration_min|round|int }} min</td></tr>
{% if journey.original_distance_km is not none %}<tr><th>Original order distance</th><td>{{ '%.1f'|format(journey.original_distance_km) }} km</td></tr>{% endif %}
<tr><th>Fuel efficiency / price</th><td>{{ journey.kmpl }} km/L at Rs. {{ '%.0f'|format(journey.price) }} per litre</td></tr>
<tr><th>Fuel required</th><td>{{ '%.2f'|format(journey.fuel_litres) }} L</td></tr>
<tr><th>Estimated fuel cost</th><td>Rs. {{ '%.0f'|format(journey.fuel_cost) }}</td></tr>
<tr><th>Data source</th><td>{{ journey.source }} (no live traffic)</td></tr>
</table>
<h3>Visiting order</h3>
<table><tr><th>#</th><th>Stop</th><th>Address</th></tr>
{% for s in journey.stops %}<tr><td>{{ loop.index }}</td><td>{{ s.label }}{% if s.fixed %} (fixed){% endif %}</td><td>{{ s.address }}</td></tr>{% endfor %}
</table>
{% if journey.notes %}<p><b>Notes:</b> {{ journey.notes }}</p>{% endif %}
{% else %}
<h1>Monthly summary: {{ month }}</h1>
<p class="muted">RouteWise AI · {{ rows|length }} journey(s)</p>
<table><tr><th>Journey</th><th>Status</th><th>Distance</th><th>Time</th><th>Fuel cost</th></tr>
{% for j in rows %}<tr><td>{{ j.title }}</td><td>{{ j.status }}</td><td>{{ '%.1f'|format(j.distance_km) }} km</td>
<td>{{ j.duration_min|round|int }} min</td><td>Rs. {{ '%.0f'|format(j.fuel_cost) }}</td></tr>{% endfor %}
<tr><th>Total</th><th></th><th>{{ '%.1f'|format(rows|sum(attribute='distance_km')) }} km</th>
<th>{{ rows|sum(attribute='duration_min')|round|int }} min</th><th>Rs. {{ '%.0f'|format(rows|sum(attribute='fuel_cost')) }}</th></tr>
</table>
{% endif %}
<p class="muted">Estimates are based on OpenStreetMap/OSRM road data and exclude live traffic.</p>
</body></html>"""


@app.get("/report/<int:jid>")
def report_journey(jid):
    if not session.get("uid"):
        abort(401)
    db = get_db()
    row = db.execute(JOURNEY_SELECT + "WHERE r.id = ? AND r.user_id = ?", (jid, session["uid"])).fetchone()
    if row is None:
        abort(404)
    journey = _attach_stops(db, [_journey_summary(row)])[0]
    return render_template_string(REPORT_TEMPLATE, journey=journey, title=journey["title"])


@app.get("/report/month/<month>")
def report_month(month):
    if not session.get("uid"):
        abort(401)
    if not re.fullmatch(r"\d{4}-\d{2}", month):
        abort(404)
    db = get_db()
    rows = [_journey_summary(r) for r in db.execute(
        JOURNEY_SELECT + "WHERE r.user_id = ? AND strftime('%Y-%m', r.created_at) = ? ORDER BY r.created_at",
        (session["uid"], month)).fetchall()]
    return render_template_string(REPORT_TEMPLATE, journey=None, rows=rows, month=month, title=f"Monthly summary {month}")


def _open_browser(port):
    time.sleep(1.2)
    try:
        webbrowser.open(f"http://127.0.0.1:{port}")
    except Exception:
        pass


if __name__ == "__main__":
    port = Config.PORT
    print("\n  RouteWise AI is starting...")
    print(f"  Open  http://127.0.0.1:{port}  in your browser  (press Ctrl+C to stop)\n")
    provider = ai.active_provider()
    print(f"  AI assistant: {provider.title() + ' API connected' if provider else 'no API key found - using calculated guidance (see README)'}\n")
    threading.Thread(target=_open_browser, args=(port,), daemon=True).start()
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
