"""Inside a test machine: hand the agent's requests on to a relay that holds a real sign-in, so none is copied here.
    python3 through.py <maker's host> <port of the relay on 127.0.0.1>      it stands where the stand-in stood"""
import http.client, ssl, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailers", "upgrade", "proxy-authorization", "host", "content-length"}


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def go(self):
        if self.headers.get("Transfer-Encoding", "").lower() == "chunked":
            body = b""
            while n := int(self.rfile.readline().split(b";")[0], 16):
                body += self.rfile.read(n); self.rfile.readline()
            self.rfile.readline()
        else:
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        c = http.client.HTTPConnection("127.0.0.1", int(sys.argv[2]), timeout=900)
        try:
            c.request(self.command, self.path, body or None, {k: v for k, v in self.headers.items() if k.lower() not in HOP})
            r = c.getresponse()
        except OSError:
            self.send_error(502); return
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in HOP:
                self.send_header(k, v)
        self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        while part := r.read1(65536):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(part), part)); self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n"); c.close()

    do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = go


if __name__ == "__main__":
    s = ThreadingHTTPServer(("127.0.0.77", 8443), H)
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); c.load_cert_chain("/opt/standin/s.crt", "/opt/standin/s.key")
    s.socket = c.wrap_socket(s.socket, server_side=True); s.serve_forever()
