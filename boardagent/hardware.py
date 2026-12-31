"""Linux peripheral tools. Observe through bound drivers, never hand /dev to a build."""
import os
from pathlib import Path
import re
import socket
import struct
from time import monotonic

from .core import record
from .uart import blocked_reason, transfer


def text(path):
    try:
        return path.read_text(encoding="utf8", errors="replace").strip()[:160]
    except OSError:
        return ""


def devices(path, pattern):
    return sorted(p for p in path.glob("*") if re.fullmatch(pattern, p.name))


def driver(path):
    link = path / "driver"
    return link.resolve().name if link.is_symlink() else ""


def inventory(info, root=Path("/")):
    sysfs, dev = root/"sys", root/"dev"
    cls = sysfs/"class"
    chips = {}
    for chip in devices(cls/"gpio", r"gpiochip\d+"):
        chips[chip.name] = dict(label=text(chip/"label"), base=text(chip/"base"), lines=text(chip/"ngpio"),
                                node="", readable=False)
        if not (chip/"device").exists():
            continue
        for node in devices(sysfs/"bus/gpio/devices", r"gpiochip\d+"):
            if node.resolve().parent == (chip/"device").resolve():
                chips[chip.name].update(node=node.name, readable=os.access(dev/node.name, os.R_OK))
                break
    uart = {}
    for node in devices(dev, r"tty(?:S|ACM|USB|FIQ)\d+"):
        target = cls/"tty"/node.name
        blocked = blocked_reason(info, node.name)
        uart[node.name] = dict(driver=driver(target/"device"), irq=text(target/"irq"),
                               fifo=text(target/"xmit_fifo_size"), blocked=blocked or "",
                               accessible=os.access(node, os.R_OK | os.W_OK))
    adapters, clients, rtc = {}, {}, {}
    for node in devices(sysfs/"bus/i2c/devices", r"i2c-\d+|\d+-[a-f0-9]{4}"):
        if node.name.startswith("i2c-"):
            adapters[node.name] = text(node/"name")
        else:
            clients[node.name] = dict(name=text(node/"name"), driver=driver(node))
    for node in devices(cls/"rtc", r"rtc\d+"):
        parent = (node/"device").resolve().name
        if parent in clients:
            rtc[node.name] = dict(address=parent, name=text(node/"name"),
                                  date=text(node/"date"), time=text(node/"time"))
    spi = {}
    for node in devices(sysfs/"bus/spi/devices", r"spi\d+\.\d+"):
        spi[node.name] = dict(driver=driver(node), modalias=text(node/"modalias"),
                              stats={k: text(node/"statistics"/k) for k in ("messages","bytes","errors","timedout")})
    can = {}
    for node in devices(cls/"net", r"(?:v?can)\d+"):
        can[node.name] = dict(state=text(node/"operstate"), mtu=text(node/"mtu"),
                              up=bool(int(text(node/"flags") or "0", 0) & 1),
                              stats={k: text(node/"statistics"/k) for k in
                                     ("rx_packets","tx_packets","rx_errors","tx_errors")})
    return dict(gpio=chips, uart=uart, i2c=dict(adapters=adapters, clients=clients, rtc=rtc),
                spi=spi, can=can)


def summary(hw):
    i2c = hw["i2c"]
    return {
        "gpio": "，".join(f"{v['label']} · {v['lines']} 线" for v in hw["gpio"].values()) or "未发现控制器",
        "uart": "，".join(k+("（禁止使用）" if v["blocked"] else "") for k,v in hw["uart"].items()) or "无串口",
        "i2c": f"{len(i2c['adapters'])} 条总线，{len(i2c['clients'])} 个内核登记设备" +
               "".join(f"，{d['name']} · {d['date']} {d['time']}" for d in i2c["rtc"].values()),
        "spi": "，".join(f"{k} · {v['driver'] or v['modalias']} · 消息 {v['stats']['messages'] or '未知'}"
                         f" · 错误 {v['stats']['errors'] or '未知'}" for k,v in hw["spi"].items()) or "无已登记 SPI 设备",
        "can": "，".join(k+(" 已启用" if v["up"] else " 未启用") for k,v in hw["can"].items()) or "无 CAN 接口",
    }


def gpio_line(node, offset):
    import fcntl
    buf = bytearray(struct.pack("=II32s32s", offset, 0, b"", b""))
    fd = os.open("/dev/"+node, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        fcntl.ioctl(fd, 0xC048B402, buf)
    finally:
        os.close(fd)
    _, flags, name, owner = struct.unpack("=II32s32s", buf)
    return dict(offset=offset, name=name.rstrip(b"\0").decode(errors="replace"),
                consumer=owner.rstrip(b"\0").decode(errors="replace"), used=bool(flags&1),
                output=bool(flags&2), active_low=bool(flags&4))


def listen(name):
    frames = []
    with socket.socket(socket.AF_CAN, socket.SOCK_RAW, socket.CAN_RAW) as bus:
        bus.bind((name,))
        end = monotonic()+2
        while len(frames) < 16 and monotonic() < end:
            bus.settimeout(max(.01, end-monotonic()))
            try:
                frame = bus.recv(16)
            except socket.timeout:
                break
            can_id, size, data = struct.unpack("=IB3x8s", frame)
            frames.append(dict(id=hex(can_id & 0x1fffffff), flags=hex(can_id >> 29), data=data[:size].hex()))
    return frames


def loopback(name):
    import fcntl
    import select
    import termios
    import tty
    fd = os.open("/dev/"+name, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd, termios.TCSANOW)
            attrs = termios.tcgetattr(fd)
            attrs[2] = (attrs[2] | termios.CLOCAL | termios.CREAD) & ~termios.CRTSCTS & ~termios.CSTOPB
            attrs[4] = attrs[5] = termios.B115200
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            class Port:
                def write(self, data):
                    return os.write(fd, data)
                def read(self, n):
                    data = b""
                    end = monotonic()+.5
                    while len(data)<n and select.select([fd], [], [], max(0, end-monotonic()))[0]:
                        chunk = os.read(fd, n-len(data))
                        if not chunk:
                            break
                        data += chunk
                    return data
            return transfer(Port(), 4, seconds=3)
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, old)
    finally:
        os.close(fd)


def probe(board, info, body):
    hw = inventory(info)
    op, name = body.get("op"), body.get("device", "")
    item = record(board, "local", "peripheral", device=name, operation=op)
    def finish(verdict, reason, metrics=None):
        return dict(item, verdict=verdict, reason=reason, metrics=metrics or {})
    if not isinstance(name, str) or len(name)>40:
        raise ValueError()
    try:
        if op == "inventory":
            return finish("INFO", "已读取内核登记信息与驱动计数", hw)
        if op == "gpio":
            chip = hw["gpio"][name]
            offset = body["offset"]
            if type(offset) is not int or not 0 <= offset < int(chip["lines"]):
                raise ValueError()
            if not chip["readable"]:
                return finish("BLOCKED", "当前用户没有 GPIO 字符设备读取权限", chip)
            return finish("PASS", "已读取线状态，未申请或切换方向", gpio_line(chip["node"], offset))
        if op == "rtc":
            rtc = hw["i2c"]["rtc"][name]
            return finish("PASS" if rtc["time"] else "BLOCKED", "通过 I²C RTC 驱动读取时钟", rtc)
        if op == "spi":
            stats = hw["spi"][name]
            errs = stats["stats"]["errors"]
            status = "BLOCKED" if not errs.isdigit() else ("WARN" if int(errs) else "PASS")
            return finish(status, "SPI 驱动累计计数，未发起传输", stats)
        if op == "can":
            link = hw["can"][name]
            if not link["up"]:
                return finish("BLOCKED", "接口未启用，未更改位速率或接口状态", link)
            frames = listen(name)
            return finish("PASS" if frames else "BLOCKED", f"2 秒窗口内收到 {len(frames)} 帧经典 CAN", dict(frames=frames))
        if op == "uart":
            port = hw["uart"][name]
            if port["blocked"] or not port["accessible"] or not re.fullmatch(r"tty(?:S|USB|ACM)\d+", name):
                return finish("BLOCKED", port["blocked"] or "端口不可用")
            if body.get("confirmed") is not True:
                return finish("BLOCKED", "需核对独占端口、电平和 TX/RX 回环夹具")
            result = loopback(name)
            return finish(*result)
    except OSError as error:
        return finish("BLOCKED", f"访问失败，系统错误码 {error.errno}")
    raise ValueError("未知接口操作")
