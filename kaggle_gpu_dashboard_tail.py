# Tail: handler + main (kept separate so the builder stays small).
class Handler(_H):
    def do_GET(self):
        if self.path.startswith("/data"):
            body, ctype = _json.dumps(_status()).encode(), "application/json"
        elif self.path in ("/", "/index.html"):
            body, ctype = PAGE.encode(), "text/html; charset=utf-8"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    _threading.Thread(target=_parse_loop, daemon=True).start()
    _threading.Thread(target=_poll_kaggle, daemon=True).start()
    _threading.Thread(target=_poll_servers, daemon=True).start()
    print("Kaggle-GPU training dashboard on http://localhost:%d" % PORT, flush=True)
    print("Kernel: %s | log: %s" % (KERNEL, LIVE_LOG), flush=True)
    print("Stream with: python kaggle/stream_logs.py %s" % KERNEL, flush=True)
    _S(("127.0.0.1", PORT), Handler).serve_forever()
