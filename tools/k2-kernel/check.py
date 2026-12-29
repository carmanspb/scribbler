"""Probe K2 Unlocked's shared zImage and appended device trees on Scribbler."""
import argparse
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import tempfile

PLUS = ('gc9503cv_ue_480_800',) + tuple(
    f'st7701_9bit_spi_{suffix}_480_800' for suffix in ('dc', 'tjc', 'tjc_lc', 'tjc_lc6'))
PRO = ('st7701_9bit_mipi_tjc_480_800', 'nv3049_mipi_tjc39_480_800')


def payload(image):
    if len(image) < 48 or image[:8] != b'ANDROID!':
        raise ValueError('expected an Android boot image')
    size, = struct.unpack_from('<I', image, 8)
    page, = struct.unpack_from('<I', image, 36)
    data = image[page:page + size]
    if (page != 2048 or len(data) != size or size > 0x4000000
            or data[36:40] != bytes.fromhex('18286f01')):
        raise ValueError('expected a complete K2 ARM zImage with 2048-byte boot pages')
    return data


def handoff(panel, base=False):
    cmd = ('console=ttyS0,115200 earlycon=uart8250,mmio32,0x02500000 loglevel=8 '
           'maxcpus=1 root=/dev/mmcblk0p8 rootwait lcm_id=' + panel)
    if base:
        if panel not in PRO:
            raise ValueError('Base K2 uses the shared DSI panel path')
        cmd += ' k2_compat_model=k2'
    dts = '/dts-v1/; / { chosen { bootargs = "' + cmd + '"; }; };'
    return subprocess.run(['dtc', '-I', 'dts', '-O', 'dtb'], input=dts.encode(),
                          stdout=subprocess.PIPE, check=True).stdout


def errors(log, panel, base=False):
    model = 'Creality K2' if base else 'Creality K2 Pro' if panel in PRO else 'Creality K2 Plus'
    required = ['input: Goodix Capacitive TouchScreen',
                'fb0: sun4i-drmdrmfb', 'Waiting for root device /dev/mmcblk0p8',
                '4101000.usb: EHCI Host Controller', '4200000.usb: EHCI Host Controller']
    failures = [item for item in required if item not in log]
    if re.findall(r'Machine model: ([^\r\n]+)', log) != [model]:
        failures.append('Machine model: ' + model)
    if set(re.findall(r'k2-panel-enabled=(\S+)', log)) != {panel}:
        failures.append('panel enable')
    return failures + [item for item in ('Kernel panic', 'Oops:', 'Internal error:', 'BUG:') if item in log]


def device_errors(log, pro):
    failures = []
    for addr, port in [('2500800', 2), ('2500c00', 3), ('2501400', 5)]:
        if f'{addr}.serial: ttyS{port} at MMIO 0x{addr} ' not in log:
            failures.append(f'ttyS{port}')
    if pro and not re.search(r'mmc\d+: new high speed SDIO card at address ', log):
        failures.append('SDIO card')
    buses = dict(re.findall(r'ehci-platform (\d+)\.usb: new USB bus registered, '
                            r'assigned bus number (\d+)', log))
    for host, port in [('4101000', '1'), ('4200000', '1.2')]:
        bus = buses.get(host)
        if not bus or f'uvcvideo {bus}-{port}:1.0: Found UVC ' not in log:
            failures.append(f'UVC {host}/{port}')
    return failures


def cameras(pro, transfer):
    size = '1280x720' if pro else '1920x1080'
    return ['-chardev', 'null,id=c0', '-device',
            f'scribbler-uvc,bus=usb-bus.0,port=1,id=primary,chardev=c0,h264=on,res={size},transfer={transfer}',
            '-chardev', 'null,id=c2', '-device', 'scribbler-usb2-hub,bus=usb-bus.2,port=1',
            '-device', 'scribbler-uvc,bus=usb-bus.2,port=1.2,id=secondary,chardev=c2,res=1600x1200']


def probe(qemu, root, panel, timeout, devices, base=False):
    (root / 'args').write_bytes(handoff(panel, base))
    bus = 'dsi' if panel in PRO else 'rgb'
    wifi = 'aic8800dc' if devices and panel in PRO else 'none'
    machine = f'creality-t113,screen=480x800,panel={bus},wifi={wifi},backlight=5:PF0:low'
    command = [qemu, '-M', machine, '-nodefaults', '-display', 'none', '-serial', 'stdio',
               '-nic', 'none', '-no-reboot']
    if devices:
        command.extend(cameras(panel in PRO, devices))
    for entry in ('z,addr=0x44000000', 'args,addr=0x40000100', 'stub,addr=0x4b000000,cpu-num=0'):
        command.extend(['-device', 'loader,file=' + entry + ',force-raw=on'])
    try:
        result = subprocess.run(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        log = (exc.stdout or b'').decode(errors='replace')
        failures = errors(log, panel, base)
        if devices:
            failures.extend(device_errors(log, panel in PRO))
        return log, failures
    return result.stdout.decode(errors='replace'), [f'unexpected emulator exit {result.returncode}']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('qemu', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('logs', type=Path)
    parser.add_argument('--panel', choices=PLUS + PRO, action='append')
    parser.add_argument('--seconds', type=int, default=12)
    parser.add_argument('--include-base', action='store_true',
                        help='also exercise both permissive F021 DSI handoffs')
    parser.add_argument('--devices', choices=('bulk', 'iso'),
                        help='check UARTs, two UVC cameras and Pro AIC8800DC SDIO enumeration')
    args = parser.parse_args()
    image = args.image.read_bytes()
    kernel = payload(image)
    args.logs.mkdir(parents=True, exist_ok=False)
    digest = hashlib.sha256(image).hexdigest()
    (args.logs / 'image.sha256').write_text(digest + '\n')
    failed = False
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'z').write_bytes(kernel)
        subprocess.run(['arm-linux-gnueabihf-as', Path(__file__).with_name('entry.S').resolve(),
                        '-o', 'entry.o'], cwd=root, check=True)
        subprocess.run(['arm-linux-gnueabihf-objcopy', '-O', 'binary', 'entry.o', 'stub'],
                       cwd=root, check=True)
        cases = [(panel, False) for panel in args.panel or PLUS + PRO]
        if args.include_base:
            cases.extend((panel, True) for panel in PRO)
        for panel, base in cases:
            log, failures = probe(args.qemu.resolve(), root, panel, args.seconds, args.devices, base)
            name = ('base-' if base else '') + panel
            (args.logs / (name + '.log')).write_text(log)
            print(name, 'FAIL ' + ', '.join(failures) if failures else 'PASS', flush=True)
            failed |= bool(failures)
    return int(failed)


if __name__ == '__main__':
    raise SystemExit(main())
