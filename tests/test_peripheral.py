from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from zipfile import ZipFile

from boardagent import hardware as hw, projects, workbench, agent


class HardwareTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ws = workbench.Workspace(self.root/"workspace")
        self.data = dict(uart={"ttyS4": dict(blocked="", accessible=True),
                              "ttyFIQ0":dict(blocked="控制台", accessible=True)},
                         gpio={"gpiochip0":dict(node="gpiochip0", lines="32", readable=False)},
                         spi={"spi2.0":dict(stats=dict(errors="0"))},
                         can={"can0":dict(up=False)}, i2c=dict(adapters={},clients={},rtc={}))

    def test_i2c_rtc(self):
        path = self.root/"sys/bus/i2c/devices/5-0051"
        path.mkdir(parents=True)
        (path/"name").write_text("rtc")
        data = hw.inventory({}, self.root)
        self.assertEqual(data["i2c"]["clients"]["5-0051"]["name"],"rtc")
        self.assertFalse(data["i2c"]["rtc"])

    def probe(self, op, name, **kwargs):
        with patch.object(hw, "inventory", return_value=self.data):
            return hw.probe("dut", {}, dict(op=op,device=name,**kwargs))

    @patch("boardagent.hardware.loopback")
    def test_no_console_or_unconfirmed_uart(self, loop):
        self.assertEqual(self.probe("uart","ttyFIQ0",confirmed=True)["verdict"],"BLOCKED")
        self.assertEqual(self.probe("uart","ttyS4")["verdict"],"BLOCKED")
        loop.assert_not_called()
        loop.return_value=("PASS","OK",{"sent":4})
        self.assertEqual(self.probe("uart","ttyS4",confirmed=True)["metrics"]["sent"],4)
        loop.assert_called_once_with("ttyS4")

    @patch("boardagent.hardware.listen")
    @patch("boardagent.hardware.gpio_line")
    def test_guards(self, gpio, listen):
        self.assertEqual(self.probe("can","can0")["verdict"],"BLOCKED")
        self.assertEqual(self.probe("gpio","gpiochip0",offset=2)["verdict"],"BLOCKED")
        with self.assertRaises(ValueError):
            self.probe("gpio","gpiochip0",offset=32)
        gpio.assert_not_called()
        listen.assert_not_called()
        self.assertEqual(self.probe("spi","spi2.0")["verdict"],"PASS")
        self.data["spi"]["spi2.0"]["stats"]["errors"]="1"
        self.assertEqual(self.probe("spi","spi2.0")["verdict"],"WARN")

    def test_demo(self):
        files=projects.demo(self.ws)
        self.assertEqual(len(files),3)
        src=projects.generate(files,self.data)
        self.assertIn("periph_main.c",src["CMakeLists.txt"])
        report=dict(kind="development",metrics=dict(project=src,snapshot={}))
        with ZipFile(BytesIO(projects.archive(report))) as archive:
            self.assertIn("board.json",archive.namelist())
            self.assertIn("BA_CAN",archive.read("board_hw.h").decode())
        old=self.ws.read("periph.c")
        self.ws.save("periph.c","user code",old["version"])
        with self.assertRaises(ValueError):
            projects.demo(self.ws)
        self.assertEqual(self.ws.read("periph.c")["code"],"user code")

    def test_reject_manifest(self):
        for files in [[],["../main.c"],["include.h"],["x.c","x.c"],["x.c","CMakeLists.txt"],
                      ["x.c","board_hw.h"],["a;rm.c"]]:
            with self.assertRaises(ValueError):
                projects.sources(self.ws,files)

    def test_chat(self):
        app=Mock()
        app.status.return_value=dict(inventory={},samples=[dict(time=0)])
        app.develop.return_value=dict(id="01234567")
        result=agent.ask(app,dict(question="构建 CMake 工程 a.c b.cpp inc.h",interactive=True))
        self.assertEqual(result["job"]["id"],"01234567")
        app.develop.assert_called_once_with(dict(op="cmake",demo=False,files=["a.c","b.cpp","inc.h"]))
