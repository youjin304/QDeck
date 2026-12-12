"""Replays the OEM feature-selection method with synthetic replies and no device calls."""

import argparse
import hashlib
import os
import re
import subprocess
from pathlib import Path


def instructions(text, method):
    matches = [part for part in text.split("METHOD ")[1:]
               if part.splitlines()[0].endswith(f"::{method}()")]
    assert len(matches) == 1, method
    return [re.fullmatch(r"IL_([0-9a-f]+): ([\w.]+)(?: (.*))?", line).groups()
            for line in matches[0].splitlines()[1:]]


def replay(code, *, sku, protocol, casper=False, standard=True, gpio=False):
    values = {"IsCasperUnit": casper, "NotHaierUnit": standard or casper}
    packet = {}
    stack, locals_, visibility, intercepted = [], {}, {}, []
    offsets = {address: i for i, (address, _, _) in enumerate(code)}
    index = 0
    for _ in range(4000):
        _, op, arg = code[index]
        index += 1
        if op == "ldarg.0":
            stack.append("this")
        elif op in {"ldc.i4", "ldc.i4.s"}:
            stack.append(int(arg))
        elif op.startswith("ldc.i4."):
            stack.append(int(op[-1]))
        elif op == "ldc.r8":
            stack.append(float(arg))
        elif op == "ldstr":
            stack.append(arg.strip('"'))
        elif op in {"ldfld", "ldflda", "ldsfld"}:
            if op != "ldsfld":
                stack.pop()
            name = arg.rsplit("::", 1)[1]
            if name in {"a0", "a1", "a2"}:
                stack.append(packet.get(name, 0))
            elif "System.Boolean" in arg:
                stack.append(values.get(name, False))
            else:
                stack.append(values.get(name, name))
        elif op == "stfld":
            name = arg.rsplit("::", 1)[1]
            value = stack.pop()
            stack.pop()
            target = packet if name in {"a0", "a1", "a2"} else values
            target[name] = value
        elif op.startswith("stloc."):
            locals_[op[-1]] = stack.pop()
        elif op.startswith("ldloc."):
            stack.append(locals_[op[-1]])
        elif op == "sub":
            right = stack.pop()
            stack.append(stack.pop() - right)
        elif op == "pop":
            stack.pop()
        elif op == "box":
            continue
        elif op == "switch":
            names = arg.split(",")
            slot = stack.pop()
            if 0 <= slot < len(names):
                index = offsets[names[slot][3:]]
        elif op.startswith("br") or op.startswith(("bge.", "blt.", "bne.")):
            take = True
            if op.startswith("brfalse"):
                take = not stack.pop()
            elif op.startswith("brtrue"):
                take = bool(stack.pop())
            elif not op.startswith("br"):
                right, left = stack.pop(), stack.pop()
                take = {"bge": left >= right, "blt": left < right,
                        "bne": left != right}[op.split(".")[0]]
            if take:
                index = offsets[arg[3:]]
        elif op in {"call", "callvirt", "newobj"}:
            signature, args = arg.rsplit("(", 1)
            name = signature.rsplit("::", 1)[1]
            count = len(args[:-1].split(",")) if args != ")" else 0
            argv = [stack.pop() for _ in range(count)][::-1]
            if op == "newobj":
                stack.append(argv[0] if len(argv) == 1 else tuple(argv))
                continue
            if name == "Format":
                stack.append("")
                continue
            if name == "show":
                continue
            owner = stack.pop()
            if name == "clear":
                packet.clear()
            elif name == "ACPIPerformSMI":
                assert packet == {"a0": 0xFA00, "a1": 0x0201}, packet
                packet.update(a0=protocol, a2=sku)
                intercepted.append("U32 SKU reply")
                stack.append(True)
            elif name == "set_Visibility":
                visibility[owner] = argv[0]
            elif name == "get_Visibility":
                stack.append(visibility.get(owner, 0))
            elif name == "get_Items":
                stack.append("items")
            elif name == "CheckIsNonKeyboardLED":
                intercepted.append(name)
                values["IsNonKeyboardLED"] = argv[0] == 0x30
                stack.append(values["IsNonKeyboardLED"])
            elif name == "CheckBoardIDGPIO":
                intercepted.append(name)
                values["IsGPIOHigh"] = gpio
            elif name in {"SetInitialFanControl", "GetDefaultFanData",
                          "ParsingDefaultFanData", "ParsingDefaultSYSFanData"}:
                intercepted.append(name)
            elif name not in {"set_Source", "set_IsChecked", "set_IsSelected",
                              "set_Margin", "set_IsEnabled", "RemoveAt"}:
                raise AssertionError(arg)
        elif op == "ret":
            assert not stack, stack
            return values, visibility, intercepted
        else:
            raise AssertionError(op)
    raise AssertionError("Unexpected loop")


def extract(console):
    cecil = Path(__file__).resolve().parents[1] / "_cecil" / "lib" / "net40" / "Mono.Cecil.dll"
    script = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -LiteralPath $env:QDECK_REPLAY_CECIL
$assembly = [Mono.Cecil.AssemblyDefinition]::ReadAssembly($env:QDECK_REPLAY_CONSOLE)
try {
    $type = $assembly.MainModule.GetType('ControlCenterSpace.MainWindow')
    $method = $type.Methods | Where-Object Name -eq 'HiddenLEDControlPage'
    'METHOD ' + $method.FullName
    $method.Body.Instructions | ForEach-Object ToString
} finally {
    $assembly.Dispose()
}
"""
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return subprocess.check_output([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                   encoding="utf-8", env={**os.environ,
                                   "QDECK_REPLAY_CONSOLE": str(console.resolve(strict=True)),
                                   "QDECK_REPLAY_CECIL": str(cecil)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare-through", type=lambda s: int(s, 0), choices=range(0x30, 0x40),
                        help="compare QDeck with the OEM switch through this SKU (inclusive)")
    parser.add_argument("console", type=Path, help="path to the installed ControlCenter.exe")
    parser.add_argument("--sku", type=lambda s: int(s, 0))
    parser.add_argument("--protocol", type=lambda s: int(s, 0))
    parser.add_argument("--brand", choices=("standard", "casper", "other"))
    parser.add_argument("--gpio", choices=("low", "high"))
    args = parser.parse_args()
    source = extract(args.console)
    print("Source SHA256:", hashlib.sha256(args.console.read_bytes()).hexdigest())
    code = instructions(source, "HiddenLEDControlPage")
    print("Visibility: 0 visible, 1 hidden, - unchanged by this branch.")
    print("SKU protocol brand gpio VGAv2 Fan3 FanPage LedTab Trunk Logo TrunkFlag intercepted")
    tests = 0
    compared = 0
    if args.compare_through:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from qdeck_oem_profile import capabilities
    skus = (args.sku,) if args.sku is not None else range(0x2F, 0x41)
    protocols = (args.protocol,) if args.protocol is not None else (0x10D, 0x200)
    brands = (args.brand,) if args.brand else ("standard", "casper", "other")
    gpio_levels = (args.gpio == "high",) if args.gpio else (False, True)
    for sku in skus:
        for mode in protocols:
            for brand in brands:
                for gpio in gpio_levels:
                    fields, ui, calls = replay(code, sku=sku, protocol=mode,
                                               standard=brand == "standard",
                                               casper=brand == "casper", gpio=gpio)
                    tests += 1
                    if args.compare_through and 0x30 <= sku <= args.compare_through:
                        info = capabilities(sku, mode, brand)
                        led = ui.get("LED_Control", 0) == 0
                        keys = sum(ui.get(f"led{n}", 0) == 0 for n in (1, 2, 3))
                        expected = (bool(fields.get("IsNewVGAMode")), bool(fields.get("IsSupport3Fan")),
                                    ui.get("User_Define_Fan") == 0, 0 if fields.get("IsNonRGBKeyboard") else keys,
                                    led and ui.get("led_logo", 0) == 0, led and ui.get("led_trunk", 0) == 0)
                        actual = (info.graphics == "new", info.fans == 3, info.custom_fan,
                                  info.keyboard_zones, info.logo, info.tail)
                        if actual != expected:
                            raise ValueError((hex(sku), mode, brand, gpio, expected, actual))
                        compared += 1
                    print(f"{sku:02X} {mode:03X} {brand:8} {int(gpio)}",
                          int(bool(fields.get("IsNewVGAMode"))),
                          int(bool(fields.get("IsSupport3Fan"))),
                          *(ui.get(name, "-") for name in
                            ("User_Define_Fan", "LED_Control", "led_trunk", "led_logo")),
                          fields.get("IsHaveTrunkLED", "-"), ",".join(calls))
    print(f"{tests} branch replays completed. 0 external calls or hardware queries.")
    if args.compare_through:
        print(f"{compared} QDeck comparisons passed.")


if __name__ == "__main__":
    main()
