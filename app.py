from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import os
if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', int(os.environ.get('PORT', 10000))), SimpleHTTPRequestHandler).serve_forever()
