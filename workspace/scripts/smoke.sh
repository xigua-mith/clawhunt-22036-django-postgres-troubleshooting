#!/usr/bin/env bash
# 冒烟测试：经过 Nginx 访问首页、核心接口、探针、静态文件。
. "$(dirname "$0")/lib.sh"
bind="${HTTP_BIND:-$(env_get HTTP_BIND)}"
base="${BASE_URL:-http://127.0.0.1:${bind##*:}}"
failed=0
check() {
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$base$1" || true)
  if [ "$code" = "$2" ]; then echo "通过 $code $1"; else echo "失败 $code（期望 $2） $1"; failed=1; fi
}
check /livez 200
check /healthz 200
check / 200
check /api/assets/ 200
check /api/stats/ 200
check /admin/login/ 200
css=$(curl -s -m 10 "$base/" | grep -o '/static/assets/site[^"]*\.css' | head -n 1 || true)
check "${css:-/static/未找到样式文件}" 200
check /protected-media/x 404
echo "healthz: $(curl -s -m 10 "$base/healthz")"
exit $failed
