#!/bin/sh
# 安装 / 升级 pi-watch 的 LaunchAgent（幂等：重复跑会先卸再装）。
set -eu

DIR=$(cd "$(dirname "$0")" && pwd)
LABEL=com.xhq.pi-watch
SRC="$DIR/$LABEL.plist"
DST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_NUM=$(id -u)

mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"

# 换机器 / 换目录时不用手改 plist：把模板里的路径替换成实际路径
escaped_dir=$(printf '%s' "$DIR" | sed 's/[#&\\]/\\&/g')
escaped_home=$(printf '%s' "$HOME" | sed 's/[#&\\]/\\&/g')
sed -e "s#/Users/xhq/.pi/agent/patch/pi-watch#${escaped_dir}#g" \
    -e "s#/Users/xhq/#${escaped_home}/#g" "$SRC" > "$DST"
chmod 644 "$DST"
plutil -lint "$DST" >/dev/null

launchctl bootout "gui/$UID_NUM/$LABEL" 2>/dev/null || true
# bootout 是异步的：立刻 bootstrap 偶发 `Input/output error`，等一拍再起
sleep 1
launchctl bootstrap "gui/$UID_NUM" "$DST" 2>/dev/null || launchctl load -w "$DST"
sleep 1

if launchctl print "gui/$UID_NUM/$LABEL" 2>/dev/null | grep -q "state = running"; then
    echo "pi-watch 已安装并启动（LaunchAgent: ${LABEL}）"
else
    echo "pi-watch 已安装，但服务未进入 running；查看日志：$HOME/Library/Logs/pi-watch.err.log" >&2
fi

echo "状态：python3 $DIR/watch.py status"
echo "事件：python3 $DIR/watch.py log -n 20"
