"""Small HTTP app for exercising the customer release pipeline."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def response(path):
    if path == "/health":
        return 200, b"ok\n"
    if path == "/":
        return 200, b"Hello from the VDC PaaS!\n"
    return 404, b"Not found\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        status, body = response(self.path)
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8080), Handler) as server:
        server.serve_forever()
