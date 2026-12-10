src = open("app.py", encoding="utf-8").read().replace("\t", "    ")
lines = src.split("\n")

start = next(i for i, l in enumerate(lines) if l.strip() == "@app.after_request")
end = next(i for i in range(start, len(lines)) if lines[i].strip() == "return resp")

new_block = [
    "@app.after_request",
    "def security_headers(resp):",
    '    resp.headers["X-Content-Type-Options"] = "nosniff"',
    '    resp.headers["X-Frame-Options"] = "SAMEORIGIN"',
    '    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"',
    '    if request.path.startswith("/api/"):',
    '        resp.headers["Cache-Control"] = "no-store"',
    "    return resp",
]
lines[start:end + 1] = new_block
open("app.py", "w", encoding="utf-8").write("\n".join(lines))

print("Done. Here are the lines that were rewritten:")
for l in new_block:
    print(repr(l))
