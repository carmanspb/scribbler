"""Independent V3 CRC vectors and fail-closed D80 result assessment."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ARM = HERE.parents[1] / 'qemu/hw/arm'
CHECK = runpy.run_path(str(HERE/'d80-registration-contract.py'))['check_protocol']


class D80RegistrationTests(unittest.TestCase):
    def test_real_v3_crc_vectors_and_patch_pairs(self):
        # Driver uses polynomial 0x107 with initial zero, over exactly
        # the three-byte length/type header; DC's reserved byte is zero.
        source = r'''
#include <stdint.h>
#include <stdbool.h>
#include <assert.h>
#include "t113_aic_d80.h"
int main(void)
{
    const uint8_t a[] = {0x10, 0, 0x11};
    const uint8_t b[] = {0x14, 0, 0x11};
    const uint8_t c[] = {0x14, 4, 0x11};
    assert(d80_crc8(a) == 0xd5);
    assert(d80_crc8(b) == 0x7e);
    assert(d80_crc8(c) == 0x2a);
    assert(D80_TX_FIFO != D80_RX_FIFO);
    uint32_t words[] = {0x170134, 0xf3010000, 0x1701f0,
                        0x0100000a, 0x170208, 0x00000001};
    assert(d80_patch_pairs_valid(3, words));
    assert(!d80_patch_pairs_valid(0, words));
    assert(!d80_patch_pairs_valid(2, words));
    assert(!d80_patch_pairs_valid(4, words));
    assert(!d80_patch_pairs_valid(UINT32_MAX, words));
    for (unsigned i = 0; i < 6; ++i) {
        uint32_t value = words[i];
        words[i] = 0;  /* omitted word in the zero-initialized RAM */
        assert(!d80_patch_pairs_valid(3, words));
        words[i] = value ^ 1;  /* corrupted address or pair value */
        assert(!d80_patch_pairs_valid(3, words));
        words[i] = value;
    }
    assert(d80_patch_pairs_valid(3, words));
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path/'test.c').write_text(source)
            subprocess.run(['cc', '-std=c11', '-Wall', '-Werror', '-Wextra',
                            '-I', ARM, path/'test.c', '-o', path/'test'], check=True)
            subprocess.run([path/'test'], check=True)

    def test_boot_marker_and_messages_are_independent_of_guest_verdict(self):
        log = ('wifi: D80 U02 patch pairs valid\n'
               'wifi: D80 U02 start accepted config=00170080 patch=00174000 buffer=0017b57c\n'
               'USE AIC8800D80\nrequest firmware = fmacfw_8800d80_u02.bin\n'
               'rd_version_val=06090101\nFirmware Version: scribbler AIC8800D80 U02\n'
               'New interface create wlan0\n')
        log += ''.join(f'wifi: -> msg {x}, 4 bytes\n' for x in
                       ('0400','0402','040b','040d','007b','0080','0077','0069',
                        '0073','0000','0004','1400','1402'))
        self.assertEqual(CHECK(log, 'registered-down')['boot_accepted'], 1)
        for bad in ('D80 V3 header CRC mismatch', 'Oops:',
                    'D80 unmodeled or invalid registration message'):
            with self.assertRaises(RuntimeError):
                CHECK(log+bad, 'registered-down')
        with self.assertRaises(RuntimeError):
            CHECK(log.replace('wifi: -> msg 040d,', 'unknown'), 'registered-down')
        with self.assertRaises(RuntimeError):
            CHECK(log, 'module-load-failed')
        CHECK('wifi: D80 U02 start rejected', 'module-load-failed')
        CHECK('', 'firmware-unavailable')

if __name__ == '__main__':
    unittest.main()
