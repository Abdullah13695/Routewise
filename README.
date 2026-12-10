# RouteWise AI — build & run
1. Put `httplib.h` (cpp-httplib) and `json.hpp` (nlohmann/json) in `backend/` (single-header downloads from their GitHub pages).
2. Install OpenSSL dev libs (Ubuntu: `sudo apt install libssl-dev`).
3. Build: `cd backend && g++ -std=c++17 -O2 main.cpp -o ../routewise -lssl -lcrypto -pthread`
4. Run from the project root: `export GEMINI_API_KEY=your_key && ./routewise` then open http://localhost:8080
5. Database (later modules): `mysql -u root -p < schema.sql`
