#!/bin/sh
# Start temporary units on the Forlinx OK3588 as the existing deployment owner.
set -eu
cd /userdata/BoardAgent
ip=${1:?Supply the LAN IPv4 address matching the existing certificate}
test -r boardagent.pyz
test -x runtime/llama-server
test -s models/Qwen3-0.6B-Q8_0.gguf
test -s .boardagent-web/cert.pem
openssl x509 -in .boardagent-web/cert.pem -noout -checkip "$ip" | grep -q 'does match'
if ! systemctl is-active --quiet boardagent-model; then
    sudo systemd-run --unit=boardagent-model --collect --uid=forlinx --working-directory=/userdata/BoardAgent -p NoNewPrivileges=true -p UMask=0077 -p Restart=on-failure -p RestartSec=5 -p MemoryMax=1800M /usr/bin/taskset -c 4-7 /userdata/BoardAgent/runtime/llama-server -m models/Qwen3-0.6B-Q8_0.gguf --alias Qwen3-0.6B --host 127.0.0.1 --port 8181 -c 2048 -t 4 -np 1 --no-webui --log-disable --reasoning-budget 0 --jinja
fi
if ! systemctl is-active --quiet boardagent-web; then
    sudo systemd-run --unit=boardagent-web --collect --uid=forlinx --working-directory=/userdata/BoardAgent -p NoNewPrivileges=true -p UMask=0077 -p Restart=on-failure -p RestartSec=3 /usr/bin/python3 -IB /userdata/BoardAgent/boardagent.pyz --out /userdata/BoardAgent/runs web --keys /userdata/BoardAgent/.boardagent-web --board rk3588-01 --bind "$ip" --port 8765
fi
systemctl is-active boardagent-model boardagent-web
