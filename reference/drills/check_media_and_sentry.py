"""在 web 容器内执行：验证附件鉴权链路，以及错误聚合占位能真正发出事件。"""
import http.cookiejar
import http.server
import os
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request

received = []


class Sink(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        received.append((self.path, len(self.rfile.read(int(self.headers.get("Content-Length") or 0)))))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


sink = http.server.HTTPServer(("127.0.0.1", 9999), Sink)
threading.Thread(target=sink.serve_forever, daemon=True).start()
os.environ["SENTRY_DSN"] = "http://public@127.0.0.1:9999/1"  # 本机假接收端，不是真实 DSN

import django  # noqa: E402

django.setup()
import logging  # noqa: E402

import sentry_sdk  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.core.files.base import ContentFile  # noqa: E402

from assets.models import Asset  # noqa: E402

password = secrets.token_urlsafe(16)
User = get_user_model()
User.objects.filter(username="drill-admin").delete()
user = User.objects.create_superuser("drill-admin", password=password)
asset = Asset.objects.first()
asset.attachment.save("演练附件.txt", ContentFile("hello".encode()))
url = "http://nginx/media/" + urllib.parse.quote(asset.attachment.name)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


jar = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), NoRedirect)


def get(target, data=None):
    request = urllib.request.Request(target, data=data, headers={"Host": "localhost"})
    try:
        response = opener.open(request, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    return getattr(response, "status", None) or response.code, response.headers, response.read()


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)

require(get(url)[0] == 302, "未登录访问没有重定向")
require(get(url.replace("/media/", "/protected-media/"))[0] == 404, "附件可绕过鉴权")
print("未登录访问附件:", get(url)[0])
print("绕过鉴权直接访问 /protected-media/:", get(url.replace("/media/", "/protected-media/"))[0])
page = get("http://nginx/admin/login/")[2].decode()
token = re.search(r'csrfmiddlewaretoken" value="([^"]+)"', page).group(1)
form = {"username": "drill-admin", "password": password, "csrfmiddlewaretoken": token, "next": "/admin/"}
print("登录:", get("http://nginx/admin/login/", urllib.parse.urlencode(form).encode())[0])
status, headers, body = get(url)
print("登录后访问附件:", status, headers["Content-Type"], headers["X-Content-Type-Options"], body)
require(status == 200 and body == b"hello" and headers["X-Content-Type-Options"] == "nosniff", "附件响应错误")
asset.attachment.delete()
user.delete()

try:
    raise RuntimeError("演练：错误聚合")
except RuntimeError:
    logging.getLogger("drill").exception("演练异常")
sentry_sdk.flush(5)
print("错误聚合接收端收到:", received)

require(any(p == "/api/1/envelope/" and n > 0 for p, n in received), "未收到错误事件")
