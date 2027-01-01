#!/usr/bin/env bash
. "$(dirname "$0")/lib.sh"
bind="${HTTP_BIND:-$(env_get HTTP_BIND)}"
export BASE_URL="${BASE_URL:-http://127.0.0.1:${bind##*:}}"
export EXPECT_VERSION="${APP_VERSION:-$(env_get APP_VERSION)}"
python3 - <<'PY'
import http.client, json, os, re, urllib.parse
base = urllib.parse.urlsplit(os.environ["BASE_URL"])
def check(path, status=200):
    cls = http.client.HTTPSConnection if base.scheme == "https" else http.client.HTTPConnection
    conn = cls(base.hostname, base.port, timeout=12)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read()
    rid = response.getheader("X-Request-ID", "")
    if response.status != status or not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", rid):
        raise SystemExit(f"失败 {path} HTTP {response.status} 或请求 ID 不正确")
    print("通过", status, path)
    conn.close()
    return body

def require(ok, reason):
    if not ok:
        raise SystemExit("失败 " + reason)

require(json.loads(check("/livez")).get("status") == "ok", "进程存活")
ready = json.loads(check("/healthz"))
require(ready.get("status") == ready.get("db") == "ok", "数据库就绪")
require(ready.get("version") == os.environ["EXPECT_VERSION"], "版本未切换")
home = check("/").decode()
assets = json.loads(check("/api/assets/"))["results"]
stats = json.loads(check("/api/stats/"))
require(isinstance(assets, list) and isinstance(stats, dict), "响应格式")
require(all(type(v) is int and v >= 0 for v in stats.values()), "统计类型")
require(sum(stats.values()) >= len(assets) and all(stats.get(a["status"], 0) > 0 for a in assets), "统计与列表不一致")
if assets:
    require(json.loads(check(f"/api/assets/{assets[0]['id']}/")) == assets[0], "详情与列表不符")
require(b"csrfmiddlewaretoken" in check("/admin/login/"), "登录表单")
css = re.search(r'(/static/assets/site\.[a-f0-9]+\.css)', home)
require(css and check(css[1]).strip(), "样式文件")
check("/protected-media/x", 404)
print("healthz:",json.dumps(ready))
PY
