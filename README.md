# Routewise
// RouteWise AI - C++ backend (Modules 2,3,4,5). Build: see README.md
#define CPPHTTPLIB_OPENSSL_SUPPORT
#include "httplib.h"      // https://github.com/yhirose/cpp-httplib (single header)
#include "json.hpp"       // https://github.com/nlohmann/json (single header)
#include <algorithm>
#include <iostream>
#include <string>
#include <vector>
#include <cstdlib>
#include <numeric>
using json = nlohmann::json;
using Matrix = std::vector<std::vector<double>>;

// ---- STEP A: ask OSRM for a distance + duration matrix between all points ----
static bool osrmTable(const json& pts, Matrix& dist, Matrix& dur) {
  std::string c;
  for (auto& p : pts) c += (c.empty() ? "" : ";") + std::to_string(p["lon"].get<double>()) + "," + std::to_string(p["lat"].get<double>());
  httplib::Client cli("http://router.project-osrm.org");
  cli.set_read_timeout(20);
  auto r = cli.Get("/table/v1/driving/" + c + "?annotations=duration,distance");
  if (!r || r->status != 200) return false;
  auto j = json::parse(r->body, nullptr, false);
  if (j.is_discarded() || j.value("code", "") != "Ok") return false;
  dist = j["distances"].get<Matrix>(); dur = j["durations"].get<Matrix>();
  return true;
}
// ---- STEP B: ask OSRM for the drawable road geometry of a final order ----
static json osrmGeometry(const json& pts, const std::vector<int>& o) {
  std::string c;
  for (int i : o) c += (c.empty() ? "" : ";") + std::to_string(pts[i]["lon"].get<double>()) + "," + std::to_string(pts[i]["lat"].get<double>());
  httplib::Client cli("http://router.project-osrm.org");
  auto r = cli.Get("/route/v1/driving/" + c + "?overview=full&geometries=geojson");
  if (!r || r->status != 200) return nullptr;
  auto j = json::parse(r->body, nullptr, false);
  if (j.is_discarded() || j["routes"].empty()) return nullptr;
  return j["routes"][0]["geometry"];
}
static double pathCost(const Matrix& m, const std::vector<int>& o) {
  double s = 0; for (size_t i = 0; i + 1 < o.size(); i++) s += m[o[i]][o[i + 1]]; return s;
}
// ---- STEP C: Nearest Neighbor builds a first order (point 0 = start) ----
static std::vector<int> nearestNeighbor(const Matrix& m) {
  int n = m.size(); std::vector<int> o{0}; std::vector<bool> used(n, false); used[0] = true;
  for (int k = 1; k < n; k++) {
    int cur = o.back(), best = -1;
    for (int j = 1; j < n; j++) if (!used[j] && (best < 0 || m[cur][j] < m[cur][best])) best = j;
    used[best] = true; o.push_back(best);
  }
  return o;
}
// ---- STEP D: 2-opt improves it by reversing segments while that lowers cost.
// Segments containing a "fixed" stop are never reversed, so fixed stops keep their position. ----
static void twoOpt(const Matrix& m, std::vector<int>& o, const std::vector<bool>& fixed) {
  bool improved = true;
  while (improved) {
    improved = false;
    for (size_t i = 1; i + 1 < o.size(); i++)
      for (size_t k = i + 1; k < o.size(); k++) {
        bool ok = true;
        for (size_t t = i; t <= k; t++) if (fixed[o[t]]) ok = false;
        if (!ok) continue;
        auto cand = o; std::reverse(cand.begin() + i, cand.begin() + k + 1);
        if (pathCost(m, cand) + 1e-9 < pathCost(m, o)) { o = cand; improved = true; }
      }
  }
}
static json summarize(const json& pts, const std::vector<int>& o, const Matrix& dist, const Matrix& dur,
                      double kmpl, double price) {
  double d = pathCost(dist, o) / 1000.0, t = pathCost(dur, o) / 60.0;
  double litres = kmpl > 0 ? d / kmpl : 0;
  json names = json::array(); for (int i : o) names.push_back(pts[i]["name"]);
  // ---- STEP E (Module 4): fuel = km / (km per litre); cost = litres * price ----
  return {{"order", o}, {"names", names}, {"km", d}, {"minutes", t}, {"litres", litres}, {"cost", litres * price}};
}

int main() {
  httplib::Server svr;
  svr.set_mount_point("/", "./public");   // serves the frontend

  svr.Post("/api/optimize", [](const httplib::Request& req, httplib::Response& res) {
    auto in = json::parse(req.body, nullptr, false);
    if (in.is_discarded() || !in.contains("points") || in["points"].size() < 3) {
      res.status = 400; res.set_content(R"({"error":"Need a start and at least 2 stops"})", "application/json"); return;
    }
    json pts = in["points"]; int n = pts.size();
    Matrix dist, dur;
    if (!osrmTable(pts, dist, dur)) { res.status = 502; res.set_content(R"({"error":"Routing service unavailable"})", "application/json"); return; }
    bool byTime = in.value("objective", "distance") == "duration";
    const Matrix& m = byTime ? dur : dist;
    std::vector<bool> fixed(n, false); bool anyFixed = false;
    for (int i = 0; i < n; i++) if (pts[i].value("fixed", false)) { fixed[i] = true; anyFixed = true; }
    std::vector<int> original(n); std::iota(original.begin(), original.end(), 0);
    std::vector<int> opt = anyFixed ? original : nearestNeighbor(m);
    twoOpt(m, opt, fixed);
    double kmpl = in.value("kmpl", 12.0), price = in.value("fuelPrice", 0.0);
    json out = {{"original", summarize(pts, original, dist, dur, kmpl, price)},
                {"optimized", summarize(pts, opt, dist, dur, kmpl, price)}};
    out["original"]["geometry"] = osrmGeometry(pts, original);
    out["optimized"]["geometry"] = osrmGeometry(pts, opt);
    res.set_content(out.dump(), "application/json");
  });

  // ---- Module 5: AI assistant. The API key lives only here, in an env variable. ----
  svr.Post("/api/chat", [](const httplib::Request& req, httplib::Response& res) {
    const char* key = std::getenv("GEMINI_API_KEY");
    if (!key) { res.status = 500; res.set_content(R"({"reply":"Server has no GEMINI_API_KEY set."})", "application/json"); return; }
    auto in = json::parse(req.body, nullptr, false);
    if (in.is_discarded()) { res.status = 400; return; }
    std::string prompt = "You are RouteWise AI, a travel assistant. Use ONLY this calculated route data as context "
      "and be honest that real traffic may differ.\nROUTE DATA: " + in.value("context", json::object()).dump() +
      "\nUSER QUESTION: " + in.value("question", "");
    json part = json::object(); part["text"] = prompt;
    json content = json::object(); content["parts"] = json::array({part});
    json body = json::object(); body["contents"] = json::array({content});
    const char* model = std::getenv("GEMINI_MODEL");
    httplib::Client cli("https://generativelanguage.googleapis.com");
    cli.set_read_timeout(30);
    auto r = cli.Post(std::string("/v1beta/models/") + (model ? model : "gemini-2.0-flash") + ":generateContent?key=" + key,
                      body.dump(), "application/json");
    std::string reply = "The AI service is unavailable right now.";
    if (r && r->status == 200) {
      auto j = json::parse(r->body, nullptr, false);
      if (!j.is_discarded() && j.contains("candidates") && !j["candidates"].empty())
        reply = j["candidates"][0]["content"]["parts"][0].value("text", reply);
    }
    res.set_content(json::object({{"reply", reply}}).dump(), "application/json");
  });

  std::cout << "RouteWise AI running on http://localhost:8080\n";
  svr.listen("0.0.0.0", 8080);
}
