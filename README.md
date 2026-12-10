# RouteWise AI — Smart Route Optimization and Travel Planning System

Software Engineering semester project · Muhammad Azhar (74063) & Abdullah Nisar (73335)

A web application that plans journeys with several stops, recommends an efficient visiting
order using real road data, estimates distance, time, fuel and cost, explains the result with an
AI assistant (Gemini or Groq), and keeps a history of saved journeys.

---------------------------------------------------------------------

## 1. How to run it (VS Code)

**You need:** Python 3.9 or newer (https://www.python.org/downloads/ — on Windows tick *"Add Python to PATH"*) and an internet connection (for the map, road routing and AI).

### Fastest way
1. Unzip the folder and open it in VS Code (**File → Open Folder → routewise-ai**).
2. Open the VS Code terminal (**Terminal → New Terminal**) and run:

   **Windows:** `run.bat`
   **Mac / Linux:** `./run.sh`

   The script creates a virtual environment, installs the 2 packages, creates `.env` and starts the app.
3. Your browser opens at **http://127.0.0.1:5000**. Press `Ctrl+C` in the terminal to stop.

### Manual way (if you prefer)
```
python -m venv .venv
.venv\Scripts\activate          (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python app.py
```

Press **F5** in VS Code to run/debug with the included launch configuration.

---------------------------------------------------------------------

## 2. Turn on the AI assistant (Gemini or Groq)

The app works without a key (it gives *calculated guidance* from your route data), but for the
real AI assistant add a free key:

1. Copy `.env.example` and rename the copy to **`.env`** (the run script does this for you).
2. Get a key — **either one is enough**:
   * Gemini: https://aistudio.google.com/apikey → paste after `GEMINI_API_KEY=`
   * Groq: https://console.groq.com/keys → paste after `GROQ_API_KEY=`
3. Save `.env` and restart the app. The terminal prints *"AI assistant: Gemini API connected"*.

Rules: no quotes, no spaces, **never paste the key in chat, screenshots or GitHub.**
The key is read only by the Python server (`ai.py`); it is never sent to the browser.
If you ever expose a key, delete it in Google AI Studio / Groq and create a new one.

If a model name changes in the future, edit `GEMINI_MODEL` / `GROQ_MODEL` in `.env`.

---------------------------------------------------------------------

## 3. Features mapped to the six proposal modules

| Module | What is implemented | Where |
|---|---|---|
| 1. Authentication & profile | Register, login, logout, PBKDF2-SHA256 hashed passwords, profile editing, vehicle details (km/L, fuel price), saved frequently-visited places | `app.py`, `views.js` (Settings) |
| 2. Smart route planning | Place search (OpenStreetMap Nominatim), "pick on map", "use my location", add/remove/reorder up to 8 stops, interactive Leaflet map, road route, distance & time | `routing.py`, `planner.js` |
| 3. Route optimization | Nearest Neighbor + 2-opt + exact check of every order (small trips); objective = shortest distance **or** fastest time; **fixed stops** (lock icon); round-trip option; original vs optimized comparison | `optimizer.py`, `/api/optimize` |
| 4. Fuel & cost | km/L and Rs/L inputs, litres required, total cost, cost comparison of Original / Shortest / Fastest options | `planner.js`, `app.py` |
| 5. AI assistant | Gemini or Groq, receives route data produced by the app as context; falls back to calculated guidance; answers saved to the database for saved journeys | `ai.py` |
| 6. History & analytics | Save/update journeys, mark completed, notes, search, compare two journeys, monthly summary, optimization savings, CSV export, printable journey & monthly reports | `views.js`, `/api/journeys`, `/api/analytics`, `/report/...` |

Guests can plan, optimize and chat without an account; saving journeys requires signing in.

---------------------------------------------------------------------

## 4. Technology stack (and why it differs from the proposal)

| Component | Proposal | This implementation |
|---|---|---|
| Frontend | HTML, CSS, JavaScript | HTML, CSS, JavaScript (no framework) + Leaflet |
| Backend | C++ | **Python 3 + Flask** |
| Database | MySQL | **SQL database (SQLite)** — same 7 tables, keys and relations; MySQL script included |
| Maps | OpenStreetMap | OpenStreetMap tiles + Nominatim search |
| Routing | OSRM | OSRM (road distance, time, geometry, distance/time matrix) |
| AI | Gemini API | **Gemini or Groq** (selectable in `.env`) |
| Algorithms | Dijkstra, A*, NN, 2-opt | Nearest Neighbor, 2-opt, exact search |

**Explanation you can give your teacher:** the proposal itself says a C++ backend needs "a suitable C++ web/API layer".
Python/Flask is that layer with far less boilerplate, the same three-tier architecture is kept
(presentation → application → database), and everything the proposal requires is delivered.
SQLite is a real SQL database that needs no installation; `schema_mysql.sql` contains the identical
design for MySQL 8 if your teacher wants to see it.

**About Dijkstra and A\*:** road shortest paths are computed by the OSRM routing engine (which uses
shortest-path search internally) — the app does not re-implement Dijkstra/A\* on the road graph.
The multi-stop ordering is done by this project's own code (`optimizer.py`): Nearest Neighbor,
2-opt, and an exact search. Be ready to say this honestly in your viva.

---------------------------------------------------------------------

## 5. Architecture

```
Browser (HTML/CSS/JS + Leaflet)         <- Presentation layer
   │  JSON over HTTP (fetch)
Flask server (app.py)                   <- Application layer
   ├─ optimizer.py   Nearest Neighbor, 2-opt, exact search
   ├─ routing.py     OSRM + Nominatim (server-side calls, caching, offline fallback)
   ├─ ai.py          Gemini / Groq / calculated fallback
   └─ db.py          SQLite access
SQLite database (data/routewise.db)     <- Database layer
```

### Database tables (`schema.sql`)
`users` · `vehicles` · `locations` · `routes` · `route_stops` · `journey_history` · `ai_recommendations`
— linked with primary/foreign keys; deleting a user or journey cascades correctly.

### How optimization works
1. OSRM returns a distance matrix and a time matrix between the start and all stops (road-network values, not straight lines).
2. **Nearest Neighbor** builds a first order. **2-opt** reverses segments while that lowers the cost.
3. For up to 8 free stops the program also tests **every order** (at most 8! = 40,320) so the result is the true best for that data.
4. Locked stops keep their position; only the others are reordered.
5. The app shows Original vs Shortest distance vs Fastest time, with fuel and cost, and how each algorithm performed.

Estimates exclude live traffic, as stated in the proposal.

---------------------------------------------------------------------

## 6. Tests

```
python -m unittest discover tests -v
```
32 automated tests cover the optimizer (checked against brute force), authentication, password hashing,
privacy between users, journeys, analytics, CSV/report output, route/fuel maths, the Gemini and Groq
request formats (mocked), and fallback behaviour when services are down.

---------------------------------------------------------------------

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| `python` not recognised | Reinstall Python and tick "Add Python to PATH", then reopen VS Code |
| Port 5000 busy | Set `PORT=5001` in `.env` and open http://127.0.0.1:5001 |
| Map is grey / blank | Needs internet (tiles + Leaflet load from the web). Press Ctrl+F5 |
| "Place search is unavailable" | Needs internet; Nominatim allows ~1 search per second — wait and retry |
| Badge says "Estimated (offline)" | The public OSRM server was unreachable; straight-line estimates are used until it is back |
| Search finds nothing | Add the area/city, e.g. `Centaurus Mall Islamabad`. Search is limited to Pakistan (`GEOCODE_COUNTRIES=pk`); clear it in `.env` for worldwide |
| AI says "No AI key" | Check `.env` is named exactly `.env` (not `.env.txt`), key has no spaces/quotes, then restart |
| AI says "rejected the API key" | Key is wrong/expired; create a new one |
| Reset everything | Stop the app and delete `data/routewise.db` |

The public OSRM and Nominatim servers are free community services meant for light use — ideal for a
class project and demo. Do not run automated bulk requests against them.

---------------------------------------------------------------------

## 8. Project structure

```
routewise-ai/
├── app.py              Flask server and all API routes
├── optimizer.py        Route optimization algorithms
├── routing.py          OSRM / Nominatim access
├── ai.py               Gemini / Groq assistant
├── db.py, config.py    Database helper and settings
├── schema.sql          Database schema (used automatically)
├── schema_mysql.sql    Same design for MySQL
├── requirements.txt    Flask, requests
├── .env.example        Copy to .env and add your key
├── run.bat / run.sh    One-click start
├── static/             index.html, css/style.css, js/*.js
├── tests/              Automated tests
└── data/               Database is created here
```
